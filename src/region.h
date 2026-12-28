#pragma once

#include <cstddef>
#include <string>
#include <utility>

namespace cyclemeter
{
/// Own a permanent label and table index so every worker can find the same logical region without another
/// string lookup.
class Region
{
public:
    /// Move the label into registry-owned storage and remember its index for subsequent per-worker
    /// recording.
    Region(std::string name, std::size_t index)
        : m_name(std::move(name))
        , m_index(index)
    {
    }

    /// Expose the owned label as a non-owning view for registry lookups and report construction.
    const std::string& name() const noexcept { return m_name; }

    /// Where this region's samples live in every per-thread sample table.
    std::size_t index() const noexcept { return m_index; }

private:
    std::string m_name;
    std::size_t m_index;
};
}  // namespace cyclemeter
