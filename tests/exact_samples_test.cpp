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

class ExactSamplesTest : public ::testing::Test
{
protected:
    void SetUp() override
    {
        Options options;
        options.discard_interrupted_samples = false;
        options.exact_samples_per_region = kExactLimit;
        configure(options);
        reset();
    }
};

TEST_F(ExactSamplesTest, MergedWorkersUseExactPercentilesUntilTheWholeRegionExceedsTheLimit)
{
    const char* name = "exact_samples.shared";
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
