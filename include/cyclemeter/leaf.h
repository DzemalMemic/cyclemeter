#pragma once

#include <cyclemeter/cyclemeter.h>
#include <optional>

namespace cyclemeter
{
enum class LeafMode
{
    latency,
    cycles,
    cycles_instructions,
    full
};

/// Configure once before the first measurement to avoid opening unused events.
Options leaf_options(LeafMode mode);

/// Raw inclusive counts. Missing, interrupted and unrequested readings are absent.
/// No registry publication or subtraction of the ordinary BEGIN/END calibration.
struct LeafSample
{
    std::optional<std::uint64_t> cycles;
    std::optional<std::uint64_t> instructions;
    std::optional<std::uint64_t> latency_ns;
};

namespace detail
{
LeafSample capture_leaf(LeafMode mode, void (*invoke)(void*), void* argument);
}

/// Execute a synchronous leaf once on this thread. Exceptions propagate without a retry.
/// Use a separate empty callable to quantify this path's residual cost.
template <typename Operation>
LeafSample measure_leaf(LeafMode mode, Operation&& operation)
{
    auto call = [&operation] { operation(); };
    return detail::capture_leaf(mode, [](void* p) { (*static_cast<decltype(call)*>(p))(); }, &call);
}
}  // namespace cyclemeter
