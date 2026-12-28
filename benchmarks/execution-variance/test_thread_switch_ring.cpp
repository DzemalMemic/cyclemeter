#include "thread_switch_ring.h"

#include <array>
#include <cassert>
#include <utility>

namespace
{
using cyclemeter_benchmark::verify_switches;
using Records = std::array<perf_event_header, 4>;
constexpr auto kRecord = sizeof(perf_event_header);
constexpr auto kPair = 2 * kRecord;

/// Calls verify_switches with the given head, capacity, and switch count and reports whether it raised
/// runtime_error so the test can assert the rejection cases.
bool rejects(const Records& records, std::uint64_t head, std::uint64_t switches,
             std::uint64_t capacity = 4096)
{
    try
    {
        verify_switches(records.data(), capacity, head, switches);
        return false;
    }
    catch (const std::runtime_error&)
    {
        return true;
    }
}
}  // namespace

/// Supply synthetic OUT and IN records and malformed variants to check that the ring validator rejects
/// inconsistent counts, sizes and record types.
int main()
{
    const perf_event_header out{PERF_RECORD_SWITCH, PERF_RECORD_MISC_SWITCH_OUT, kRecord};
    const perf_event_header in{PERF_RECORD_SWITCH, 0, kRecord};
    Records pairs{out, in, out, in};
    pairs[2].misc |= PERF_RECORD_MISC_SWITCH_OUT_PREEMPT;
    verify_switches(pairs.data(), 4096, 0, 0);
    verify_switches(pairs.data(), 4096, 2 * kPair, 2);

    // Missing pairs must be detected even without a PERF_RECORD_LOST notification.
    assert(rejects(pairs, 2 * kPair, 3));
    assert(rejects(pairs, 2 * kPair, 1));
    assert(rejects(pairs, 2 * kPair, (1ULL << 40) | 2));
    assert(rejects(pairs, 0, 1));

    // Reject a partial header, an unmatched OUT and a head at or beyond the mapping capacity.
    assert(rejects(pairs, kPair + 1, 1));
    assert(rejects(pairs, kPair + kRecord, 1));
    assert(rejects(pairs, kPair, 1, kPair));
    assert(rejects(pairs, kPair, 1, kPair - 1));

    auto invalid = pairs;
    std::swap(invalid[2], invalid[3]);
    assert(rejects(invalid, 2 * kPair, 2));
    invalid = pairs;
    invalid[3] = out;
    assert(rejects(invalid, 2 * kPair, 2));
    invalid = pairs;
    invalid[1].type = PERF_RECORD_LOST;
    assert(rejects(invalid, 2 * kPair, 2));
    invalid = pairs;
    invalid[2].size = kRecord + 8;
    assert(rejects(invalid, 2 * kPair, 2));
}
