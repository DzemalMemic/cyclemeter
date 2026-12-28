#include "support.h"

#include <cyclemeter/cyclemeter.h>
#include <cyclemeter/report.h>

#include <gtest/gtest.h>

#include <stdexcept>
#include <thread>

namespace cyclemeter::test
{
namespace
{
constexpr std::uint32_t kExactLimit = 5;

/// Fixture that each test configures with a small exact-samples capacity and keeps interrupted samples, to
/// probe exact-percentile accounting.
class ExactSamplesTest : public ::testing::Test
{
protected:
    /// Installs the small per-region exact-sample limit and disables interrupted-sample discarding, then
    /// resets state so each test starts empty.
    void SetUp() override
    {
        Options options;
        options.discard_interrupted_samples = false;
        options.exact_samples_per_region = kExactLimit;
        configure(options);
        reset();
    }
};

// Two worker samples plus three on the calling thread fill the exact limit of five. The sixth forces
// histogram percentiles for the merged latency distributions. After reset a new observation can use
// exact percentiles again.
TEST_F(ExactSamplesTest, MergedWorkersUseExactPercentilesUntilTheWholeRegionExceedsTheLimit)
{
    const char* name = "exact_samples.shared";
    // Contribute two observations on another worker so the test can check the retention limit after
    // merging.
    std::thread([&] { measure_spin(name, 10, 2); }).join();
    measure_spin(name, 10, 3);

    const RegionReport within_capacity = measured(name);
    EXPECT_EQ(within_capacity.latency_ns.samples, kExactLimit);
    EXPECT_TRUE(within_capacity.latency_ns.percentiles_exact);
    EXPECT_TRUE(within_capacity.all_latency_ns.percentiles_exact);
    if (within_capacity.cycles.samples != 0)
    {
        EXPECT_TRUE(within_capacity.cycles.percentiles_exact);
    }

    measure_spin(name, 10, 1);
    const RegionReport beyond_capacity = measured(name);
    EXPECT_EQ(beyond_capacity.latency_ns.samples, kExactLimit + 1);
    EXPECT_FALSE(beyond_capacity.latency_ns.percentiles_exact);
    EXPECT_FALSE(beyond_capacity.all_latency_ns.percentiles_exact);

    reset();
    measure_spin(name, 10, 1);
    EXPECT_TRUE(measured(name).latency_ns.percentiles_exact);
}

// Once a thread has measured, a configure() that changes the exact-samples cap is rejected and the
// environment keeps the original capacity.
TEST_F(ExactSamplesTest, ExactCapacityCannotChangeAfterMeasuring)
{
    measure_spin("exact_samples.configuration", 10, 2);

    Options options;
    options.exact_samples_per_region = kExactLimit + 1;
    EXPECT_THROW(configure(options), std::logic_error);
    EXPECT_EQ(collect_report().environment.exact_samples_per_region, kExactLimit);
}
}  // namespace
}  // namespace cyclemeter::test
