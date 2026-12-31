#include <cyclemeter/async.h>
#include <algorithm>
#include <limits>
#include <stdexcept>
#include <unordered_set>

namespace cyclemeter
{
namespace
{
void add(std::optional<std::uint64_t>& sum, std::optional<std::uint64_t> value)
{
    if (!value)
        sum.reset();
    else if (sum)
    {
        if (*value > std::numeric_limits<std::uint64_t>::max() - *sum)
            throw std::overflow_error("cyclemeter: worker count overflow");
        *sum += *value;
    }
}

void accumulate_time(std::chrono::nanoseconds& sum, RequestTime start, RequestTime end)
{
    const auto elapsed = std::chrono::duration_cast<std::chrono::nanoseconds>(end - start);
    if (elapsed > std::chrono::nanoseconds::max() - sum)
        throw std::overflow_error("cyclemeter: worker time overflow");
    sum += elapsed;
}
}  // namespace
AsyncSummary summarize_request(std::uint64_t request_id, RequestTime submitted, RequestTime completed,
                               std::size_t expected_stages, std::vector<AsyncStage> stages)
{
    if (!expected_stages || stages.size() != expected_stages || submitted > completed ||
        (submitted < RequestTime{} &&
         completed.time_since_epoch() > RequestTime::duration::max() + submitted.time_since_epoch()))
        throw std::invalid_argument("cyclemeter: incomplete request or invalid time range");
    std::sort(stages.begin(), stages.end(),
              [](const AsyncStage& a, const AsyncStage& b) { return a.started < b.started; });
    std::unordered_set<std::uint64_t> seen;
    AsyncSummary result;
    result.cycles = 0;
    result.instructions = 0;
    accumulate_time(result.end_to_end, submitted, completed);
    auto covered = submitted;
    for (const auto& stage : stages)
    {
        if (stage.request_id != request_id || !seen.insert(stage.stage_id).second ||
            stage.queued < submitted || stage.queued > stage.started || stage.started > stage.finished ||
            stage.finished > completed)
            throw std::invalid_argument("cyclemeter: duplicate, unrelated or invalid stage");
        accumulate_time(result.total_queue, stage.queued, stage.started);
        accumulate_time(result.total_worker_time, stage.started, stage.finished);
        if (stage.finished > covered)
        {
            accumulate_time(result.busy_time, std::max(covered, stage.started), stage.finished);
            covered = stage.finished;
        }
        add(result.cycles, stage.work.cycles);
        add(result.instructions, stage.work.instructions);
    }
    return result;
}
}  // namespace cyclemeter
