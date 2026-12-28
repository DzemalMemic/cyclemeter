#include "counter_group.h"

#include "../timestamp.h"

#include <sys/mman.h>
#include <sys/syscall.h>
#include <unistd.h>

#include <algorithm>
#include <cerrno>
#include <cstdlib>
#include <limits>
#include <optional>
#include <string_view>

namespace cyclemeter::detail
{
namespace
{
constexpr int kNoGroupLeader = -1;
constexpr int kAccessTimingRounds = 8;

/// How the kernel names an event: a type and an identifier within that type.
struct PerfEvent
{
    std::uint32_t type;
    std::uint64_t config;
};

/// Pair a generic hardware ID with the Linux hardware event type for perf_event_open.
constexpr PerfEvent generic(std::uint64_t hardware_event) noexcept
{
    return {PERF_TYPE_HARDWARE, hardware_event};
}

/// Encode cache level, read operation and miss result into the perf configuration for a cache or TLB
/// request.
constexpr PerfEvent read_misses_of(std::uint64_t cache) noexcept
{
    return {PERF_TYPE_HW_CACHE,
            cache | (PERF_COUNT_HW_CACHE_OP_READ << 8) | (PERF_COUNT_HW_CACHE_RESULT_MISS << 16)};
}

/// Translate each public event into the type and configuration expected by Linux before opening a slot.
constexpr PerfEvent perf_event_of(HardwareEvent event) noexcept
{
    switch (event)
    {
        case HardwareEvent::ref_cycles:
            return generic(PERF_COUNT_HW_REF_CPU_CYCLES);
        case HardwareEvent::cycles:
            return generic(PERF_COUNT_HW_CPU_CYCLES);
        case HardwareEvent::instructions:
            return generic(PERF_COUNT_HW_INSTRUCTIONS);
        case HardwareEvent::branches:
            return generic(PERF_COUNT_HW_BRANCH_INSTRUCTIONS);
        case HardwareEvent::branch_misses:
            return generic(PERF_COUNT_HW_BRANCH_MISSES);
        case HardwareEvent::cache_references:
            return generic(PERF_COUNT_HW_CACHE_REFERENCES);
        case HardwareEvent::cache_misses:
            return generic(PERF_COUNT_HW_CACHE_MISSES);
        case HardwareEvent::l1_data_misses:
            return read_misses_of(PERF_COUNT_HW_CACHE_L1D);
        case HardwareEvent::l1_instruction_misses:
            return read_misses_of(PERF_COUNT_HW_CACHE_L1I);
        case HardwareEvent::data_tlb_misses:
            return read_misses_of(PERF_COUNT_HW_CACHE_DTLB);
        case HardwareEvent::instruction_tlb_misses:
            return read_misses_of(PERF_COUNT_HW_CACHE_ITLB);
        case HardwareEvent::frontend_stall_cycles:
            return generic(PERF_COUNT_HW_STALLED_CYCLES_FRONTEND);
    }
    return generic(PERF_COUNT_HW_CPU_CYCLES);
}

/// Open one event for this thread on any CPU and join the existing group when a leader is available.
int open_counter(HardwareEvent event, int group_leader, PerfScope scope) noexcept
{
    perf_event_attr attributes = perf_attributes(event, group_leader == kNoGroupLeader, scope);
    constexpr pid_t calling_thread = 0;
    constexpr int any_cpu = -1;
    return static_cast<int>(::syscall(SYS_perf_event_open, &attributes, calling_thread, any_cpu, group_leader,
                                      PERF_FLAG_FD_CLOEXEC));
}

/// Ask the host for its page size so metadata mapping and unmapping use the same extent.
std::size_t page_size() noexcept { return static_cast<std::size_t>(::sysconf(_SC_PAGESIZE)); }

/// The page through which the kernel publishes a counter's state; null when it cannot be mapped.
const volatile perf_event_mmap_page* map_state_page(int descriptor) noexcept
{
    void* page = ::mmap(nullptr, page_size(), PROT_READ, MAP_SHARED, descriptor, 0);
    return page == MAP_FAILED ? nullptr : static_cast<const volatile perf_event_mmap_page*>(page);
}

/// CYCLEMETER_COUNTER_ACCESS=user_space|system_call overrides the automatic choice between the two.
std::optional<CounterAccess> access_requested_by_environment() noexcept
{
    const char* requested = std::getenv("CYCLEMETER_COUNTER_ACCESS");
    if (requested == nullptr)
        return std::nullopt;
    if (std::string_view(requested) == "user_space")
        return CounterAccess::user_space;
    if (std::string_view(requested) == "system_call")
        return CounterAccess::system_call;
    return std::nullopt;
}

/// Time eight reads and keep the minimum to compare access costs with less influence from occasional
/// delays.
template <typename Reading>
std::uint64_t fastest_run_of(Reading&& reading) noexcept
{
    std::uint64_t fastest = std::numeric_limits<std::uint64_t>::max();
    for (int round = 0; round < kAccessTimingRounds; ++round)
    {
        const std::uint64_t begin = timestamp_before_block();
        reading();
        fastest = std::min(fastest, timestamp_after_block() - begin);
    }
    return fastest;
}
}  // namespace

/// Request grouped values and coverage times, pin the leader and exclude execution modes outside this
/// slot's scope.
perf_event_attr perf_attributes(HardwareEvent event, bool group_leader, PerfScope scope) noexcept
{
    const PerfEvent perf_event = perf_event_of(event);
    perf_event_attr attributes{};
    attributes.size = sizeof(attributes);
    attributes.type = perf_event.type;
    attributes.config = perf_event.config;
    attributes.read_format =
        PERF_FORMAT_GROUP | PERF_FORMAT_TOTAL_TIME_ENABLED | PERF_FORMAT_TOTAL_TIME_RUNNING;
    attributes.exclude_user = scope == PerfScope::kernel_only ? 1 : 0;
    attributes.exclude_kernel = scope == PerfScope::user_only ? 1 : 0;
    attributes.exclude_hv = 1;
    // A pinned group requests the PMU for the whole window. Reads can fail when it cannot be scheduled.
    attributes.pinned = group_leader ? 1 : 0;
    return attributes;
}

/// Acquire this thread's event group and select its read method before instrument calibration.
CounterGroup::CounterGroup(const CountingChoice& choice) noexcept { open(choice); }

/// Unmap metadata and close every owned descriptor so worker teardown releases the PMU resources.
CounterGroup::~CounterGroup() { close_counters(); }

/// Try the requested scopes, recover supported primary events when possible, then choose a readable backend
/// for this group.
void CounterGroup::open(const CountingChoice& choice) noexcept
{
    m_counts_kernel = choice.includes_kernel;
    open_counters(choice.events);
    if (m_opened_count == 0 && m_counts_kernel)
    {
        // Counting the kernel takes a privilege that counting the thread's own code does not.
        m_counts_kernel = false;
        open_counters(choice.events);
    }
    if (m_opened_count == 0)
        return;

    m_access = CounterAccess::system_call;
    if (choice.events.has_both_scopes())
    {
        // The events can open individually and still fail to fit together on the PMU.
        CounterValues values{};
        std::uint64_t time_gap = 0;
        if (!read_with_system_call(values, time_gap))
        {
            close_counters();
            open_counters(choice.events, false);
            if (m_opened_count == 0)
                return;
            m_access = CounterAccess::system_call;
        }
    }
    if (!can_read_in_user_space())
        return;

    const std::optional<CounterAccess> requested = access_requested_by_environment();
    const bool prefers_user_space =
        requested ? *requested == CounterAccess::user_space : user_space_reads_are_faster();
    if (prefers_user_space && access() != CounterAccess::unavailable)
        m_access = CounterAccess::user_space;
}

/// Close inherited descriptors and forget page pointers without dereferencing mappings that belong to the
/// parent process.
void CounterGroup::abandon_after_fork() noexcept
{
    for (Counter& counter : m_counters)
    {
        if (counter.descriptor >= 0)
            ::close(counter.descriptor);
        counter = Counter{};
    }
    forget_counters();
}

/// Apply the original counting choice to a fresh child group after inherited handles have been abandoned.
void CounterGroup::reopen(const CountingChoice& choice) noexcept { open(choice); }

/// Open events in order, retaining original slot indices across missing events. Require a leader page for
/// scheduling diagnostics.
void CounterGroup::open_counters(const EventList& events, bool open_kernel_only) noexcept
{
    for (std::size_t slot = 0; slot < events.size(); ++slot)
    {
        if (!open_kernel_only && events.kernel_only(slot))
            break;
        const PerfScope primary_scope = m_counts_kernel ? PerfScope::combined : PerfScope::user_only;
        const PerfScope scope = events.kernel_only(slot) ? PerfScope::kernel_only : primary_scope;
        const int descriptor = open_counter(events[slot], m_leader_descriptor, scope);
        if (descriptor < 0)
            continue;  // a processor or hypervisor may lack an event; measure the rest

        Counter& counter = m_counters[slot];
        counter.descriptor = descriptor;
        counter.page = map_state_page(descriptor);

        // The first event that opens leads the group: the others are scheduled and read together with it.
        const bool is_leader = m_leader_descriptor == kNoGroupLeader;
        if (is_leader)
        {
            if (counter.page == nullptr)
            {
                // Without the leader's page a switched-out thread would go unnoticed and pass as work.
                // A later event could lead instead, but a kernel that refuses this page refuses the next.
                close_counters();
                return;
            }
            m_leader_descriptor = descriptor;
            m_leader_page = counter.page;
        }

        m_slots_in_group_order[m_opened_count++] = slot;
        m_counted_slots = static_cast<SlotSet>(counted_slots() | bit_of(slot));
    }
}

/// Release every successfully acquired mapping and descriptor, including those obtained before a partial
/// setup failure.
void CounterGroup::close_counters() noexcept
{
    for (Counter& counter : m_counters)
    {
        if (counter.page != nullptr)
            ::munmap(const_cast<perf_event_mmap_page*>(counter.page), page_size());
        if (counter.descriptor >= 0)
            ::close(counter.descriptor);
        counter = Counter{};
    }
    forget_counters();
}

/// Clear group membership and leader references before marking access unavailable, leaving no stale
/// scheduling source.
void CounterGroup::forget_counters() noexcept
{
    m_opened_count = 0;
    m_leader_descriptor = kNoGroupLeader;
    m_leader_page = nullptr;
    give_up();
}

/// Require x86-64 and a mapped page advertising direct access for every opened slot before attempting
/// RDPMC.
bool CounterGroup::can_read_in_user_space() const noexcept
{
#if CYCLEMETER_X86_64
    for (std::size_t position = 0; position < m_opened_count; ++position)
    {
        Page* page = m_counters[m_slots_in_group_order[position]].page;
        if (page == nullptr || page->cap_user_rdpmc == 0)
            return false;
    }
    return true;
#else
    return false;
#endif
}

/// Compare the fastest direct and grouped reads. Require every direct attempt to succeed before preferring
/// user space.
bool CounterGroup::user_space_reads_are_faster() noexcept
{
    // A hypervisor may trap RDPMC, which makes it slower than the system call it is meant to avoid.
    CounterValues values{};
    std::uint64_t time_gap = 0;
    bool user_space_works = true;
    // Time repeated user-space reads and remember any failure so a fast but unusable path cannot win.
    const std::uint64_t in_user_space =
        fastest_run_of([&] { user_space_works &= read_in_user_space(values, time_gap); });
    // Time the system-call read on the same buffers to establish a comparison for user-space access.
    const std::uint64_t with_system_call = fastest_run_of([&] { read_with_system_call(values, time_gap); });
    return user_space_works && in_user_space < with_system_call;
}

/// Retry an interrupted group read, validate record size and timing, then restore sparse slot order and the
/// cumulative coverage gap.
bool CounterGroup::read_with_system_call(CounterValues& values, std::uint64_t& time_gap) noexcept
{
    values = {};
    if (access() == CounterAccess::unavailable)
        return false;

    struct
    {
        std::uint64_t count;
        std::uint64_t time_enabled;
        std::uint64_t time_running;
        std::array<std::uint64_t, kMaxHardwareEvents> values;
    } group{};

    ssize_t bytes_read = 0;
    do
    {
        bytes_read = ::read(m_leader_descriptor, &group, sizeof(group));
    } while (bytes_read < 0 && errno == EINTR);

    const auto expected_bytes = static_cast<ssize_t>(sizeof(std::uint64_t) * (3 + m_opened_count));
    if (bytes_read != expected_bytes || group.count != m_opened_count ||
        group.time_running > group.time_enabled)
    {
        // Typically end of file: the kernel could not keep the pinned group on the processor and has
        // disabled it for good.
        give_up();
        return false;
    }

    time_gap = group.time_enabled - group.time_running;
    for (std::size_t position = 0; position < m_opened_count; ++position)
        values[m_slots_in_group_order[position]] = group.values[position];
    return true;
}

/// Mark access and active slots unavailable after a permanent read failure so future samples can still
/// report elapsed time.
void CounterGroup::give_up() noexcept
{
    m_access = CounterAccess::unavailable;
    m_counted_slots = kNoSlots;
}
}  // namespace cyclemeter::detail
