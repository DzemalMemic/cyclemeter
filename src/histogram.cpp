#include "histogram.h"

#include <algorithm>
#include <cmath>

namespace cyclemeter::detail
{
/// Allocate optional storage for exact observations up front so recording never needs to grow the retained
/// array.
Histogram::Histogram(std::uint32_t exact_capacity)
    : m_exact_capacity(exact_capacity)
    , m_exact_values(exact_capacity != 0 ? std::make_unique<SingleWriterValue[]>(exact_capacity) : nullptr)
{
}

/// Sort a copy only when retention covers the entire tally. An empty result directs the caller to
/// full-population buckets.
std::vector<std::uint64_t> Histogram::sorted_values(std::uint64_t expected_count) const
{
    const std::uint32_t count = m_exact_count.load(std::memory_order_acquire);
    if (count != expected_count)
        return {};

    std::vector<std::uint64_t> sorted;
    sorted.reserve(count);
    for (std::uint32_t index = 0; index < count; ++index)
        sorted.push_back(m_exact_values[index].load());
    std::sort(sorted.begin(), sorted.end());
    return sorted;
}

/// Add every bucket but copy only as many exact observations as fit. The caller detects incomplete
/// retention using the merged tally.
void Histogram::merge(const Histogram& other) noexcept
{
    for (std::size_t bucket = 0; bucket < kBucketCount; ++bucket)
        m_buckets[bucket].add(other.m_buckets[bucket].load());

    const std::uint32_t exact_count =
        std::min(other.m_exact_count.load(std::memory_order_acquire),
                 m_exact_capacity - m_exact_count.load(std::memory_order_relaxed));
    for (std::uint32_t index = 0; index < exact_count; ++index)
        record_exact(other.m_exact_values[index].load());
}

/// Reset bucket counts and the visible exact length while retaining allocated storage for the next
/// measurement phase.
void Histogram::clear() noexcept
{
    for (SingleWriterValue& bucket : m_buckets)
        bucket.store(0);
    m_exact_count.store(0, std::memory_order_release);
}

/// Locate the bucket containing a one-based rank and return its lower or upper edge to bound interval
/// uncertainty.
std::uint64_t Histogram::rank_bound(std::uint64_t rank, bool upper) const noexcept
{
    for (std::size_t bucket = 0; bucket < kBucketCount; ++bucket)
    {
        const auto count = m_buckets[bucket].load();
        if (count < rank)
        {
            rank -= count;
            continue;
        }
        if (bucket < 2 * kBucketsPerOctave)
            return bucket;
        const auto width = std::uint64_t{1} << ((bucket >> kPrecisionBits) - 1);
        const auto first = typical_value_of(bucket) - width / 2;
        return upper ? first + (width - 1) : first;
    }
    return 0;
}

/// Accumulate bucket counts to the requested nearest rank and return the bucket representative, or zero for
/// an empty histogram.
std::uint64_t Histogram::value_at_quantile(double quantile) const noexcept
{
    std::uint64_t recorded = 0;
    for (const SingleWriterValue& bucket : m_buckets)
        recorded += bucket.load();
    if (recorded == 0)
        return 0;

    const double exact_rank = std::ceil(quantile * static_cast<double>(recorded));
    const std::uint64_t rank = std::clamp<std::uint64_t>(static_cast<std::uint64_t>(exact_rank), 1, recorded);

    std::uint64_t seen = 0;
    for (std::size_t bucket = 0; bucket < kBucketCount; ++bucket)
    {
        seen += m_buckets[bucket].load();
        if (seen >= rank)
            return typical_value_of(bucket);
    }
    return typical_value_of(kBucketCount - 1);
}
}  // namespace cyclemeter::detail
