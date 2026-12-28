#pragma once

#include "single_writer_value.h"

#include <array>
#include <atomic>
#include <cstddef>
#include <cstdint>
#include <memory>
#include <vector>

namespace cyclemeter::detail
{
/// Counts values in buckets that widen with the value: one bucket per value below 32, then 32 buckets per
/// power of two. A bucket is therefore never wider than 1/32 of the values it holds.
class Histogram
{
public:
    static constexpr unsigned kPrecisionBits = 5;
    static constexpr std::uint64_t kBucketsPerOctave = std::uint64_t{1} << kPrecisionBits;
    static constexpr std::size_t kBucketCount = (64 - kPrecisionBits + 1) * kBucketsPerOctave;

    /// Reserve a bounded exact prefix when requested. Zero capacity keeps only the fixed bucket array.
    explicit Histogram(std::uint32_t exact_capacity = 0);

    /// Increment a bucket for every observation, including those retained exactly, so overflow can fall
    /// back to the full distribution.
    void record(std::uint64_t value) noexcept
    {
        m_buckets[bucket_of(value)].add(1);
        if (m_exact_capacity != 0)
            record_exact(value);
    }
    /// Combine counts and bounded exact storage for a report spanning several workers.
    void merge(const Histogram& other) noexcept;
    /// Forget the observations without releasing the preallocated buffers used by the next phase.
    void clear() noexcept;
    /// Expose the retention limit so a snapshot can allocate matching storage before copying.
    std::uint32_t exact_capacity() const noexcept { return m_exact_capacity; }

    /// Sorted values when all samples fit. An empty result means percentiles must use the buckets.
    std::vector<std::uint64_t> sorted_values(std::uint64_t expected_count) const;

    /// The value below which the given fraction of the recorded values lies; 0 when nothing was recorded.
    std::uint64_t value_at_quantile(double quantile) const noexcept;

    /// Outer endpoint of the bucket containing the one-based order statistic.
    std::uint64_t rank_bound(std::uint64_t rank, bool upper) const noexcept;

    /// Without a branch, so that recording costs the same number of instructions for every value: a block
    /// that encloses other measurements has that cost taken out as a constant.
    static constexpr std::size_t bucket_of(std::uint64_t value) noexcept
    {
        // Treating small values as if bit 5 were set gives them a shift of zero, hence a bucket of their own.
        const unsigned highest_bit = 63U - static_cast<unsigned>(__builtin_clzll(value | kBucketsPerOctave));
        const unsigned shift = highest_bit - kPrecisionBits;
        return static_cast<std::size_t>(std::uint64_t{shift} * kBucketsPerOctave + (value >> shift));
    }

    /// The middle of the values a bucket holds.
    static constexpr std::uint64_t typical_value_of(std::size_t bucket) noexcept
    {
        if (bucket < kBucketsPerOctave)
            return bucket;
        const unsigned shift = static_cast<unsigned>(bucket >> kPrecisionBits) - 1U;
        const std::uint64_t smallest = (kBucketsPerOctave + (bucket & (kBucketsPerOctave - 1))) << shift;
        const std::uint64_t width = std::uint64_t{1} << shift;
        return smallest + width / 2;
    }

private:
    /// Store the next exact value if space remains and publish the length only after writing the slot.
    void record_exact(std::uint64_t value) noexcept
    {
        const std::uint32_t count = m_exact_count.load(std::memory_order_relaxed);
        if (count < m_exact_capacity)
        {
            m_exact_values[count].store(value);
            m_exact_count.store(count + 1, std::memory_order_release);
        }
    }

    const std::uint32_t m_exact_capacity;
    std::unique_ptr<SingleWriterValue[]> m_exact_values;
    std::atomic<std::uint32_t> m_exact_count{0};
    std::array<SingleWriterValue, kBucketCount> m_buckets;
};
}  // namespace cyclemeter::detail
