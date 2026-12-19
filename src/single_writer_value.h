#pragma once

#include <atomic>
#include <cstdint>

namespace cyclemeter::detail
{
/// A number that one thread updates and any thread may read. Updates are plain loads and stores, so they cost
/// the writer nothing extra, and a reader always sees a value that was really stored.
class SingleWriterValue
{
public:
    constexpr explicit SingleWriterValue(std::uint64_t initial = 0) noexcept
        : m_value(initial)
    {
    }

    std::uint64_t load() const noexcept { return m_value.load(std::memory_order_relaxed); }
    void store(std::uint64_t value) noexcept { m_value.store(value, std::memory_order_relaxed); }
    void add(std::uint64_t amount) noexcept { store(load() + amount); }

    void lower_to(std::uint64_t value) noexcept
    {
        if (value < load())
            store(value);
    }

    void raise_to(std::uint64_t value) noexcept
    {
        if (value > load())
            store(value);
    }

private:
    std::atomic<std::uint64_t> m_value;
};
}  // namespace cyclemeter::detail
