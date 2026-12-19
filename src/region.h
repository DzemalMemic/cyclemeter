#pragma once

#include <cstddef>
#include <string>
#include <utility>

namespace cyclemeter
{
class Region
{
public:
    Region(std::string name, std::size_t index)
        : m_name(std::move(name))
        , m_index(index)
    {
    }

    const std::string& name() const noexcept { return m_name; }

    /// Where this region's samples live in every per-thread sample table.
    std::size_t index() const noexcept { return m_index; }

private:
    std::string m_name;
    std::size_t m_index;
};
}  // namespace cyclemeter
