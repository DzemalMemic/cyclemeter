#include <cyclemeter/async.h>
#include <gtest/gtest.h>
#include <future>
#include <stdexcept>

namespace cyclemeter::test
{
using namespace std::chrono_literals;
TEST(LeafSampleTest, DoesNotInventUnrequestedValuesOrRetryExceptions)
{
    int calls = 0;
    const auto sample = measure_leaf(LeafMode::latency, [&] { ++calls; });
    ASSERT_TRUE(sample.latency_ns);
    EXPECT_FALSE(sample.cycles);
    EXPECT_FALSE(sample.instructions);
    const auto cycles = measure_leaf(LeafMode::cycles, [&] { ++calls; });
    EXPECT_FALSE(cycles.latency_ns);
    EXPECT_FALSE(cycles.instructions);
    EXPECT_THROW(measure_leaf(LeafMode::cycles_instructions,
                              [&]
                              {
                                  ++calls;
                                  throw std::runtime_error("stop");
                              }),
                 std::runtime_error);
    EXPECT_EQ(calls, 3);
    EXPECT_TRUE(leaf_options(LeafMode::latency).events.empty());
    EXPECT_EQ(leaf_options(LeafMode::cycles).events.size(), 1u);
    EXPECT_EQ(leaf_options(LeafMode::full).events.size(), 2u);
}

TEST(AsyncStageTest, SumsLocalCountsWithoutDoubleCountingOverlap)
{
    const RequestTime t{};
    AsyncStage a{1, 1, t, t + 2ns, t + 10ns, {4, 3, {}}};
    AsyncStage b{1, 2, t + 1ns, t + 6ns, t + 12ns, {5, {}, {}}};
    const auto summary = summarize_request(1, t, t + 13ns, 2, {b, a});
    EXPECT_EQ(summary.total_worker_time, 14ns);
    EXPECT_EQ(summary.busy_time, 10ns);
    EXPECT_EQ(summary.total_queue, 7ns);
    EXPECT_EQ(summary.end_to_end, 13ns);
    EXPECT_EQ(summary.cycles, 9u);
    EXPECT_FALSE(summary.instructions);
    EXPECT_THROW(summarize_request(1, t, t + 13ns, 2, {a, a}), std::invalid_argument);
    EXPECT_THROW(summarize_request(1, t, t + 13ns, 2, {a}), std::invalid_argument);
    EXPECT_THROW(summarize_request(2, t, t + 13ns, 1, {a}), std::invalid_argument);
    EXPECT_THROW(summarize_request(1, t, t + 9ns, 1, {a}), std::invalid_argument);
    b.work.cycles = UINT64_MAX;
    EXPECT_THROW(summarize_request(1, t, t + 13ns, 2, {a, b}), std::overflow_error);
}

TEST(AsyncStageTest, WorkersPublishCompletedValuesThroughFutures)
{
    const auto start = std::chrono::steady_clock::now();
    auto worker = [start](unsigned id) { return measure_stage(42, id, start, [] {}); };
    auto a = std::async(std::launch::async, worker, 1);
    auto b = std::async(std::launch::async, worker, 2);
    std::vector<AsyncStage> stages{a.get(), b.get()};
    const auto summary = summarize_request(42, start, std::chrono::steady_clock::now(), 2, stages);
    EXPECT_GE(summary.end_to_end, summary.busy_time);
    EXPECT_GE(summary.total_worker_time, summary.busy_time);
}
}  // namespace cyclemeter::test
