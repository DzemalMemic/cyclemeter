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
/// Select which execution modes a single perf event includes, allowing primary and kernel-only readings to
/// share a group.
enum class PerfScope
{
    user_only,
    kernel_only,
    combined,
};

/// Build the Linux event attributes separately from opening the descriptor so tests can verify scope and
/// leader policy.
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
    /// Release the group's mappings and file descriptors when the measuring worker leaves.
    ~CounterGroup();

    /// Prevent copying because the descriptors and mappings have a single closing owner.
    CounterGroup(const CounterGroup&) = delete;
    /// Preserve this worker's group and avoid overwriting live resource handles with another group's
    /// handles.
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

    /// Keep one event's descriptor beside its optional metadata page for both grouped reads and direct
    /// access.
    struct Counter
    {
        int descriptor = -1;
        Page* page = nullptr;
    };

    /// Sign-extend the hardware value at its advertised width and add the kernel offset to reconstruct the
    /// logical count.
    static std::uint64_t extend(std::uint64_t raw, unsigned width, std::int64_t offset) noexcept
    {
        const unsigned shift = 64U - width;
        const auto delta = static_cast<std::int64_t>(raw << shift) >> shift;
        return static_cast<std::uint64_t>(offset) + static_cast<std::uint64_t>(delta);
    }

    /// Read one mapped counter under its metadata sequence and optionally capture that page's
    /// enabled-minus-running time.
    static bool read_page(Page* page, std::uint64_t& value, std::uint64_t* leader_gap) noexcept;
#if CYCLEMETER_X86_64
    /// Prepare two pages before the first fence. Only the pair containing the leader reports a gap.
    static bool read_pair(Page* first, Page* second, std::uint64_t& left, std::uint64_t& right,
                          std::uint64_t* leader_gap) noexcept;
    /// Keep the four-event path out of the two-event capture code.
    [[gnu::noinline]] bool read_four(CounterValues& values, std::uint64_t& time_gap) const noexcept
    {
        return read_pair(m_leader_page, m_counters[1].page, values[0], values[1], &time_gap) &&
               read_pair(m_counters[2].page, m_counters[3].page, values[2], values[3], nullptr);
    }

#endif
    /// Read the active slot mask directly, using specialized dense paths or the original slot mapping for
    /// sparse groups.
    bool read_in_user_space(CounterValues& values, std::uint64_t& time_gap) const noexcept;
    /// Retrieve all group members through the leader and reject malformed results before publishing their
    /// coverage gap.
    bool read_with_system_call(CounterValues& values, std::uint64_t& time_gap) noexcept;

    /// Apply scope fallbacks and choose a read method once so calibration and later captures use the same
    /// backend.
    void open(const CountingChoice& choice) noexcept;
    /// Add supported events in request order, optionally omitting the kernel suffix when a mixed group
    /// cannot run.
    void open_counters(const EventList& events, bool open_kernel_only = true) noexcept;
    /// Check all opened slots for direct access so one unsupported page cannot produce a partial RDPMC
    /// snapshot.
    bool can_read_in_user_space() const noexcept;
    /// Compare direct and system-call timings to avoid a slow virtualized RDPMC path when selecting the
    /// backend.
    bool user_space_reads_are_faster() noexcept;
    /// Disable further reads while leaving resource ownership intact for eventual cleanup.
    void give_up() noexcept;
    /// Unmap and close each owned counter before clearing the group's bookkeeping.
    void close_counters() noexcept;
    /// Invalidate the leader, membership and access state after resources have been released or abandoned.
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

/// Read the hardware index and width under an even sequence. Retry a changed sequence to avoid combining
/// unrelated metadata.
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

        // RDPMC can execute out of order. Give each counter a defined position in the snapshot.
        _mm_lfence();
        const std::uint64_t raw = static_cast<std::uint64_t>(__rdpmc(static_cast<int>(hardware_counter - 1)));
        value = extend(raw, width, page->offset);
        if (leader_gap != nullptr)
            *leader_gap = page->time_enabled - page->time_running;
    } while (page->lock != sequence);
    return true;
}

/// Keep both RDPMC reads ordered. Fall back to individual snapshots if either sequence changed.
inline bool CounterGroup::read_pair(Page* first, Page* second, std::uint64_t& left, std::uint64_t& right,
                                    std::uint64_t* leader_gap) noexcept
{
    const auto seq0 = first->lock;
    const auto seq1 = second->lock;
    const auto index0 = first->index;
    const auto index1 = second->index;
    const unsigned width0 = first->pmc_width;
    const unsigned width1 = second->pmc_width;
    if (((seq0 | seq1) & 1U) || !index0 || !index1 || !first->cap_user_rdpmc || !second->cap_user_rdpmc ||
        width0 - 1U >= 64U || width1 - 1U >= 64U)
        return false;
    const auto offset0 = first->offset;
    const auto offset1 = second->offset;
    if (leader_gap != nullptr)
        *leader_gap = first->time_enabled - first->time_running;
    _mm_lfence();
    const auto raw0 = __rdpmc(static_cast<int>(index0 - 1));
    _mm_lfence();
    const auto raw1 = __rdpmc(static_cast<int>(index1 - 1));
    if (first->lock != seq0 || second->lock != seq1)
        return read_page(first, left, leader_gap) && read_page(second, right, nullptr);
    left = extend(raw0, width0, offset0);
    right = extend(raw1, width1, offset1);
    return true;
}

/// Read dense two- and four-slot groups in pairs. Sparse groups retain their requested slot order.
inline bool CounterGroup::read_in_user_space(CounterValues& values, std::uint64_t& time_gap) const noexcept
{
    // User-space access requires a mapped page for every opened slot. With a dense prefix
    // the first page leads the group and no secondary counter needs to read timing data.
    constexpr SlotSet one = bit_of(0);
    constexpr SlotSet two = one | bit_of(1);
    constexpr SlotSet four = two | bit_of(2) | bit_of(3);
    const auto slots = counted_slots();
    values = {};
    if (slots == two)
        return read_pair(m_leader_page, m_counters[1].page, values[0], values[1], &time_gap);
    if (slots == four)
        return read_four(values, time_gap);
    if (slots == one)
        return read_page(m_leader_page, values[0], &time_gap);
    for (std::size_t index = 0; index < m_opened_count; ++index)
    {
        const auto slot = m_slots_in_group_order[index];
        if (!read_page(m_counters[slot].page, values[slot], index == 0 ? &time_gap : nullptr))
            return false;
    }
    return true;
}

#else

/// Reject a direct page read on non-x86 builds where the x86 counter instruction is unavailable.
inline bool CounterGroup::read_page(Page*, std::uint64_t&, std::uint64_t*) noexcept { return false; }

/// Keep the common read interface on architectures that can only obtain group values through the kernel.
inline bool CounterGroup::read_in_user_space(CounterValues&, std::uint64_t&) const noexcept { return false; }

#endif
}  // namespace cyclemeter::detail
