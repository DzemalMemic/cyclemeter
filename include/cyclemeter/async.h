#pragma once

#include <cyclemeter/leaf.h>
#include <chrono>

namespace cyclemeter
{
using RequestTime = std::chrono::steady_clock::time_point;

/// All timestamps belong to one process. Publish a completed value to the collector
/// through the application's existing queue or future.
struct AsyncStage
{
    std::uint64_t request_id;
    std::uint64_t stage_id;
    RequestTime queued;
    RequestTime started;
    RequestTime finished;
    LeafSample work;
};

template <typename Operation>
AsyncStage measure_stage(std::uint64_t request_id, std::uint64_t stage_id, RequestTime queued,
                         Operation&& operation)
{
    const auto started = std::chrono::steady_clock::now();
    auto work = measure_leaf(LeafMode::full, operation);
    return {request_id, stage_id, queued, started, std::chrono::steady_clock::now(), work};
}

struct AsyncSummary
{
    std::chrono::nanoseconds end_to_end{};
    std::chrono::nanoseconds total_queue{};
    std::chrono::nanoseconds total_worker_time{};
    std::chrono::nanoseconds busy_time{};  // Union of the worker intervals.
    std::optional<std::uint64_t> cycles;
    std::optional<std::uint64_t> instructions;
};

/// Call after joining workers. Require the declared count and distinct stage IDs.
/// Missing counter readings invalidate only that total. Throw on invalid timelines or overflow.
AsyncSummary summarize_request(std::uint64_t request_id, RequestTime submitted, RequestTime completed,
                               std::size_t expected_stages, std::vector<AsyncStage> stages);
}  // namespace cyclemeter
