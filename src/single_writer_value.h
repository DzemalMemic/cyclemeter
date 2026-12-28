#pragma once

#include <atomic>
#include <cstdint>

namespace cyclemeter::detail
{
/// One worker owns the updates. Other threads can read this field with a relaxed atomic load.
/// The owner can use a load followed by a store instead of an atomic read-modify-write operation.
/// Reading several fields consistently still requires the table snapshot protocol.
class SingleWriterValue
{
public:
    /// Initialize one atomic field with the caller's identity value, including the special minimum used by
    /// an empty tally.
    constexpr explicit SingleWriterValue(std::uint64_t initial = 0) noexcept
        : m_value(initial)
    {
    }

    /// Read one relaxed atomic value. The table's version checks provide consistency across fields during a
    /// snapshot.
    std::uint64_t load() const noexcept { return m_value.load(std::memory_order_relaxed); }
    /// Replace this field from the owning worker without making it a synchronization point for the entire
    /// observation.
    void store(std::uint64_t value) noexcept { m_value.store(value, std::memory_order_relaxed); }
    /// Add with a load and store because only the owner updates this field. Concurrent writers could lose
    /// increments.
    void add(std::uint64_t amount) noexcept { store(load() + amount); }

    /// Keep the smaller observed value for a running minimum without a multi-writer compare-and-swap loop.
    void lower_to(std::uint64_t value) noexcept
    {
        if (value < load())
            store(value);
    }

    /// Keep the larger observed value for a running maximum while preserving single-writer ownership.
    void raise_to(std::uint64_t value) noexcept
    {
        if (value > load())
            store(value);
    }

private:
    std::atomic<std::uint64_t> m_value;
};
}  // namespace cyclemeter::detail
