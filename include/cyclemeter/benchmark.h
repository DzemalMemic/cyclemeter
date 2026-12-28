#pragma once

#include <cyclemeter/cyclemeter.h>
#include <cyclemeter/report.h>
#include <functional>
#include <utility>

#include <algorithm>
#include <array>
#include <chrono>
#include <optional>
#include <stdexcept>

namespace cyclemeter
{
/// Result of timing trial batches outside the registry. Reaching the size limit can leave
/// either flag false. Planning executes the callback and does not restore application state.
struct BatchPlan
{
    unsigned size;
    bool target_reached;
    bool stable;
};

namespace detail
{
/// Close the active measurement with its batch size. Passing zero preserves failure diagnostics while
/// excluding partial work.
void end_batch(Region& region, const Measurement& begin, unsigned operations) noexcept;

/// Compare the spread of three window medians to the smallest positive duration so a slow first window
/// cannot hide a ramp.
inline bool warmup_converged(const std::array<std::chrono::steady_clock::duration, 3>& medians)
{
    const auto bounds = std::minmax_element(medians.begin(), medians.end());
    return bounds.first->count() > 0 && *bounds.second - *bounds.first <= *bounds.first * 0.03;
}

/// Check the central three of five ordered durations against the median, ignoring a single extreme on
/// either side.
inline bool stable_trials(const std::array<std::chrono::steady_clock::duration, 5>& sorted)
{
    // Require a tight central spread even when a single trial was interrupted.
    return sorted[2].count() > 0 && sorted[3] - sorted[1] <= sorted[2] / 20;
}
}  // namespace detail

/// Time repeatable work outside the recorded region. Stop increasing the workload after eight
/// target durations even if the host remains noisy. The caller can inspect the reason for stopping.
template <typename Operation>
BatchPlan plan_batch(Operation&& operation, std::chrono::nanoseconds target = std::chrono::microseconds(10),
                     unsigned limit = 65536)
{
    if (limit == 0 || target.count() <= 0)
        throw std::invalid_argument("cyclemeter: positive batch limit and target required");

    using Clock = std::chrono::steady_clock;
    for (unsigned size = 1;; size = size > limit / 2 ? limit : 2 * size)
    {
        std::array<Clock::duration, 5> trials;
        for (auto& trial : trials)
        {
            const auto start = Clock::now();
            for (unsigned i = 0; i < size; ++i)
                operation();
            trial = Clock::now() - start;
        }
        std::sort(trials.begin(), trials.end());
        const auto median = trials[2];
        const bool stable = detail::stable_trials(trials);
        if (size == limit || (median >= target && (stable || median / 8 >= target)))
            return {size, median >= target, stable};
    }
}

/// Return only plan_batch().size. Use plan_batch directly to check stability and target duration.
template <typename Operation>
unsigned choose_batch_size(Operation&& operation,
                           std::chrono::nanoseconds target = std::chrono::microseconds(10),
                           unsigned limit = 65536)
{
    return plan_batch(operation, target, limit).size;
}

/// Report how many five-trial windows ran and whether the last three medians agreed before the limit.
struct WarmupResult
{
    unsigned windows;
    bool stable;
};

/// Warm a repeatable batch until three consecutive window medians agree within 3%.
template <typename Operation>
WarmupResult warm_up(Operation&& batch, unsigned max_windows = 20)
{
    if (!max_windows)
        throw std::invalid_argument("cyclemeter: positive warm-up limit required");
    using Clock = std::chrono::steady_clock;
    std::array<Clock::duration, 3> recent{};
    for (unsigned window = 0; window < max_windows; ++window)
    {
        std::array<Clock::duration, 5> trials;
        for (auto& trial : trials)
        {
            const auto start = Clock::now();
            batch();
            trial = Clock::now() - start;
        }
        std::sort(trials.begin(), trials.end());
        recent[window % recent.size()] = trials[2];
        if (window >= 2 && detail::warmup_converged(recent))
            return {window + 1, true};
    }
    return {max_windows, false};
}

/// Run size operations and record one observation per selected batch. Statistics remain per batch.
/// A selected exception closes an incomplete batch and is rethrown. Keep the size fixed per region.
template <typename Operation>
void measure_batch(Region& region, unsigned size, Operation&& operation)
{
    if (size == 0)
        throw std::invalid_argument("cyclemeter: batch size must be positive");
    const auto begin = begin_measurement();
    try
    {
        for (unsigned i = 0; i < size; ++i)
            operation();
    }
    catch (...)
    {
        detail::end_batch(region, begin, 0);
        throw;
    }
    detail::end_batch(region, begin, size);
}

/// Identify which variant occupied the outer positions, allowing reversed execution orders to share the
/// same B-over-A convention.
enum class CycleQuartetOrder
{
    abba,
    baab,
};

/// Keep four counts in execution order with their variant order. A missing count invalidates the quartet
/// without shifting positions.
struct CycleQuartet
{
    CycleQuartetOrder order = CycleQuartetOrder::abba;
    std::array<std::optional<double>, 4> cycles;  ///< Cycle counts in execution order.
};

/// Estimate the B-over-A cycle change in percent from four ABBA/BAAB quartets.
/// Leave invalid windows unset. A quartet needs four finite positive counts.
/// Returns no estimate with fewer than three complete quartets or a nonfinite result.
/// This is one paired observation. Use independent observations for a decision interval.
std::optional<double> paired_cycle_change_percent(const std::array<CycleQuartet, 4>& quartets);

/// A/A calibration only. Each trial is an independent, equal-work process estimate.
/// Elapsed time includes invalid attempts. Discard these trials before comparing A and B.
inline constexpr std::array<unsigned, 4> cycle_window_sizes{1, 4, 12, 48};

/// Collect ten optional A/A changes for one window length. Include time spent on rejected attempts when
/// comparing costs.
struct CycleWindowTrials
{
    std::array<std::optional<double>, 10> aa_change_percent{};
    std::chrono::nanoseconds elapsed{};
};

/// Rank eligible lengths by upper-quartile absolute log error times the square root of seconds per valid
/// trial. Keep the first tie. Supply trials in cycle_window_sizes order. Freeze the choice for both
/// controls. No eligible size means no estimate.
std::optional<unsigned> choose_cycle_window(const std::array<CycleWindowTrials, 4>& trials);

/// Combine repeated four-quartet estimates within one process into one observation, requiring
/// at least 90% valid groups. Keep missing groups in the vector as nullopt.
std::optional<double> paired_cycle_groups_percent(const std::vector<std::optional<double>>& group_changes);

/// Optional process estimate for broad, symmetric noise. Same coverage gate as paired_cycle_groups_percent.
/// With at least ten valid groups, trim one fifth from each log tail and average the rest.
/// Otherwise use the log median. Choose the estimator before collecting comparison samples.
std::optional<double> trimmed_cycle_groups_percent(const std::vector<std::optional<double>>& group_changes);

/// Settings for the separate cycles-only slope estimator. Relative errors are fractions
/// (0.001 means 0.1%). Four sizes are measured per run, up to four times the step.
struct BenchmarkOptions
{
    double target_relative_error = 0.001;
    double confidence_level = 0.95;
    unsigned max_batch_size = 65536;
    unsigned runs = 15;
    unsigned samples_per_size = 11;
    unsigned seed = 42;
    unsigned fixed_batch_step = 0;  ///< Zero selects the step with a pilot.
    bool retain_samples = false;
};

/// One slope fitted to the raw cycle medians at step, 2 * step, 3 * step and 4 * step.
struct BenchmarkRun
{
    std::array<double, 4> batch_medians{};
    std::array<std::vector<double>, 4> raw_cycles;  ///< By ascending batch size, before compensation.
    double cycles_per_operation = 0;
    double relative_residual = 0;
};

/// Read quality before the estimate. The interval and MAD describe run slopes in cycles per
/// operation. The largest batch diagnostics are raw cycles per batch. No region is published.
struct BenchmarkResult
{
    std::string name;
    CounterAccess access = CounterAccess::unavailable;
    unsigned batch_step = 0;
    unsigned discarded = 0;  ///< Rejected attempts during the measured runs, excluding setup and calibration.
    unsigned samples = 0;    ///< Accepted windows over all sizes and runs, not individual operations.
    unsigned warmup_windows = 0;
    bool warmup_stable = false;
    double empty_before = 0;
    double empty_after = 0;
    double calibration_drift = 0;
    double cycles_per_operation = 0;
    double mad = 0;
    double confidence_level = 0;
    std::pair<double, double> interval{};
    double relative_uncertainty = 0;
    double relative_residual = 0;
    std::string_view quality = "unavailable";
    std::vector<BenchmarkRun> runs;
    bool pilot_limited = false;  ///< No tested step met the pilot target within its size or time budget.
    double largest_batch_median = 0;
    double largest_batch_p99 = 0;  ///< Nearest rank in raw cycles. The maximum for fewer than 100 counts.

    /// Write the quality and available cycle estimate to standard output for an interactive benchmark.
    void print() const;
    /// Send the same summary to a caller-selected stream so logs can be kept separate from measurement
    /// data.
    void print(std::ostream& out) const;
};

namespace detail
{
using PilotSamples = std::array<std::array<double, 9>, 4>;
/// Maximum relative spread or fit residual, or infinity when the signal cannot cover the read cost.
double pilot_score(PilotSamples counts, double empty, double target);
/// Stop before an expensive step doubling when projected pilot time reaches the budget and a usable
/// fallback exists.
bool pilot_budget_exhausted(std::chrono::steady_clock::duration elapsed,
                            std::chrono::steady_clock::duration last_candidate, bool has_fallback) noexcept;
/// Return the median of all six pairwise slopes in cycles per operation to cancel constant boundary cost.
double batch_slope(const std::array<double, 4>& medians, unsigned step);
/// Select symmetric order statistics by binomial tail probability to bound the median of independent run
/// slopes.
std::pair<double, double> median_interval(std::vector<double> values, double confidence);
}  // namespace detail

/// Calls batch(size) synchronously for planning, warm-up, conditioning and measurement.
/// The callback must perform exactly size repeatable operations. Do not fork, change threads or
/// reconfigure counters inside it. Unavailable counters return an empty result without running work.
/// Invalid options throw std::invalid_argument. Eight failed attempts at a window throw std::runtime_error.
BenchmarkResult benchmark_batches(std::string_view name, const std::function<void(unsigned)>& batch,
                                  const BenchmarkOptions& options = {});

/// Estimate steady-state cycles per operation. The caller must keep the result of the work observable.
template <typename Operation>
BenchmarkResult benchmark(std::string_view name, Operation&& operation, const BenchmarkOptions& options = {})
{
    // Adapt one operation to the batch interface by invoking it exactly the requested number of times.
    return benchmark_batches(
        name,
        [&](unsigned size)
        {
            for (unsigned i = 0; i < size; ++i)
                operation();
        },
        options);
}
}  // namespace cyclemeter
