#include <cyclemeter/benchmark.h>

#include "capture.h"

#include <cmath>
#include <iostream>
#include <limits>
#include <random>

namespace cyclemeter
{
namespace
{
using Batch = std::function<void(unsigned)>;

/// Sort a copy and average the two central positions for even sizes. This estimator uses a different
/// convention from region percentiles.
template <typename Values>
double median(Values values)
{
    std::sort(values.begin(), values.end());
    const auto middle = values.size() / 2;
    return (values[middle] + values[(values.size() - 1) / 2]) / 2.0;
}

/// Reject unsupported confidence, run counts, batch bounds and error targets before any callback can change
/// application state.
void validate(const BenchmarkOptions& options)
{
    if (!(options.target_relative_error > 0 && options.target_relative_error < 1) ||
        !(options.confidence_level >= 0.90 && options.confidence_level <= 0.99) ||
        options.max_batch_size < 4 || options.max_batch_size > 65536 ||
        options.fixed_batch_step > options.max_batch_size / 4 || options.runs < 9 || options.runs > 101 ||
        options.samples_per_size < 3 || options.samples_per_size > 1000)
        throw std::invalid_argument("cyclemeter: invalid benchmark options");
}

// Separate the counter lifetime from the application's registry. No logging, timestamps,
// region bookkeeping or allocations occur inside a cycle window.
class CycleReader
{
public:
    detail::CounterGroup counters{detail::CountingChoice{detail::EventList({HardwareEvent::cycles})}};
    unsigned discarded = 0;

    /// Bracket a batch with cycle reads and CPU checks. Return no count when placement, scheduling or
    /// counter coverage changes.
    std::optional<double> read(const Batch& batch, unsigned size)
    {
        const int cpu = detail::current_cpu();
        const auto sequence = counters.schedule_sequence();
        std::uint64_t begin = 0, end = 0, gap = 0, final_gap = 0;
        if (cpu < 0 || !counters.read_cycles(begin, gap))
            return std::nullopt;
#if CYCLEMETER_X86_64
        _mm_lfence();
#endif
        batch(size);
        if (!counters.read_cycles(end, final_gap) || end < begin || final_gap != gap ||
            counters.schedule_sequence() != sequence || detail::current_cpu() != cpu)
            return std::nullopt;
        return static_cast<double>(end - begin);
    }

    /// Retry a rejected window up to eight total attempts, counting each failure so unstable hosts remain
    /// visible to the caller.
    double sample(const Batch& batch, unsigned size)
    {
        for (int attempt = 0; attempt < 8; ++attempt)
        {
            if (const auto value = read(batch, size))
                return *value;
            ++discarded;
        }
        throw std::runtime_error("cyclemeter: no uninterrupted counter window");
    }

    /// Take the median of 31 no-op windows to estimate the reader's fixed cost without subtracting it from
    /// individual batches.
    double empty()
    {
        // Supply an empty callable to measure the reader's own cost using the same call path as a real
        // batch.
        const Batch noop = [](unsigned) {};
        std::array<double, 31> costs{};
        for (double& cost : costs)
            cost = sample(noop, 0);
        return median(costs);
    }
};

/// Prime the largest candidate batch until the time or repetition limit is reached to reduce cold-start
/// bias.
void warm_batches(const Batch& batch, unsigned size)
{
    using Clock = std::chrono::steady_clock;
    const auto end = Clock::now() + std::chrono::milliseconds(5);
    for (unsigned i = 0; i < 256; ++i)
    {
        batch(size);
        if (Clock::now() >= end)
            break;
    }
}

/// Remove the fitted slope and compare residuals with their median intercept. Scale the worst departure by
/// the step signal.
double relative_fit_residual(std::array<double, 4> medians, double cycles_per_step)
{
    for (unsigned i = 0; i < medians.size(); ++i)
        medians[i] -= cycles_per_step * (i + 1);
    const double intercept = median(medians);
    const auto bounds = std::minmax_element(medians.begin(), medians.end());
    return std::max(intercept - *bounds.first, *bounds.second - intercept) / std::max(1.0, cycles_per_step);
}

// Double the candidate step until the pilot meets its target or exhausts its budget. Keep pilot
// observations out of inference.
unsigned choose_step(CycleReader& reader, const Batch& batch, const BenchmarkOptions& options, bool& limited)
{
    using Clock = std::chrono::steady_clock;
    constexpr unsigned samples_per_visit = 3;
    const unsigned limit = options.max_batch_size / 4;
    unsigned best_step = limit;
    double best_score = std::numeric_limits<double>::infinity();
    const auto pilot_start = Clock::now();
    for (unsigned step = 1;; step = std::min(2 * step, limit))
    {
        const auto candidate_start = Clock::now();
        warm_batches(batch, 4 * step);
        const double empty = reader.empty();
        detail::PilotSamples counts{};
        for (unsigned first = 0; first < counts.front().size(); first += samples_per_visit)
        {
            for (unsigned visit = 0; visit < counts.size(); ++visit)
            {
                const unsigned index = (first / samples_per_visit) % 2 == 0 ? visit : 3 - visit;
                const unsigned size = (index + 1) * step;
                batch(size);
                for (unsigned sample = first; sample < first + samples_per_visit; ++sample)
                    counts[index][sample] = reader.sample(batch, size);
            }
        }
        const auto score = detail::pilot_score(counts, empty, options.target_relative_error);
        if (score <= options.target_relative_error)
            return step;
        if (score < best_score)
        {
            best_score = score;
            best_step = step;
        }
        const auto candidate_end = Clock::now();
        if (step == limit ||
            detail::pilot_budget_exhausted(candidate_end - pilot_start, candidate_end - candidate_start,
                                           std::isfinite(best_score)))
        {
            limited = true;
            return best_step;
        }
    }
}

/// Check three successive five-sample medians for agreement in both elapsed time and cycles before
/// collecting run slopes.
WarmupResult warm_cycles(CycleReader& reader, const Batch& batch, unsigned step)
{
    using Clock = std::chrono::steady_clock;
    // A few short, nearly identical windows can all land in the initial frequency ramp.
    warm_batches(batch, 4 * step);
    std::array<Clock::duration, 3> times{};
    std::array<double, 3> cycles{};
    for (unsigned window = 0; window < 20; ++window)
    {
        std::array<double, 5> costs{};
        std::array<Clock::duration, 5> durations{};
        for (std::size_t i = 0; i < costs.size(); ++i)
        {
            const auto begin = Clock::now();
            costs[i] = reader.sample(batch, 4 * step);
            durations[i] = Clock::now() - begin;
        }
        std::sort(durations.begin(), durations.end());
        times[window % 3] = durations[2];
        cycles[window % 3] = median(costs);
        const auto bounds = std::minmax_element(cycles.begin(), cycles.end());
        if (window >= 2 && detail::warmup_converged(times) && *bounds.first > 0 &&
            *bounds.second <= *bounds.first * 1.03)
            return {window + 1, true};
    }
    return {20, false};
}

/// Shuffle and rotate visits across four sizes, prime each visit, then fit one slope and preserve
/// largest-batch counts for tails.
BenchmarkRun measure_run(CycleReader& reader, const Batch& batch, unsigned step, unsigned samples,
                         std::mt19937& random, bool retain_samples, std::vector<double>& largest)
{
    std::array<std::vector<double>, 4> costs;
    for (auto& group : costs)
        group.reserve(samples);
    std::array<unsigned, 4> order{0, 1, 2, 3};
    // Stay at one size long enough to amortize predictor and cache changes between visits.
    constexpr unsigned group_size = 16;
    for (unsigned sample = 0; sample < samples; sample += group_size)
    {
        if ((sample / group_size) % order.size() == 0)
            std::shuffle(order.begin(), order.end(), random);
        for (const auto index : order)
        {
            const unsigned size = (index + 1) * step;
            // Condition the loop once after each size change, outside the counter window.
            batch(size);
            for (unsigned i = 0; i < std::min(group_size, samples - sample); ++i)
                costs[index].push_back(reader.sample(batch, size));
        }
        std::rotate(order.begin(), order.begin() + 1, order.end());
    }
    largest.insert(largest.end(), costs.back().begin(), costs.back().end());
    BenchmarkRun run;
    if (retain_samples)
        run.raw_cycles = costs;
    for (unsigned i = 0; i < 4; ++i)
        run.batch_medians[i] = median(std::move(costs[i]));
    run.cycles_per_operation = detail::batch_slope(run.batch_medians, step);
    run.relative_residual = relative_fit_residual(run.batch_medians, run.cycles_per_operation * step);
    return run;
}
}  // namespace

/// Pair inner and outer means by execution order and center complete quartets in log space. Require at
/// least three to limit missing data.
std::optional<double> paired_cycle_change_percent(const std::array<CycleQuartet, 4>& quartets)
{
    std::array<double, 4> log_ratios{};
    log_ratios.fill(std::numeric_limits<double>::infinity());
    auto end = log_ratios.begin();
    for (const auto& quartet : quartets)
    {
        // Require a present, finite, positive count in each slot before forming a quartet's log ratio.
        if (!std::all_of(quartet.cycles.begin(), quartet.cycles.end(),
                         [](const auto& count) { return count && *count > 0 && std::isfinite(*count); }))
            continue;

        // Average the two positive counts as the smaller plus half the difference to avoid overflowing
        // their sum.
        const auto mean = [](double first, double second)
        {
            const auto bounds = std::minmax(first, second);
            return bounds.first + (bounds.second - bounds.first) / 2.0;
        };
        const double outer = mean(*quartet.cycles[0], *quartet.cycles[3]);
        const double inner = mean(*quartet.cycles[1], *quartet.cycles[2]);
        const auto [a, b] =
            quartet.order == CycleQuartetOrder::abba ? std::pair{outer, inner} : std::pair{inner, outer};
        // Retain tiny differences near one and avoid relying on a representable ratio at the extremes.
        *end++ = b >= a / 2.0 && a >= b / 2.0 ? std::log1p((b - a) / a) : std::log(b) - std::log(a);
    }
    const auto complete = end - log_ratios.begin();
    if (complete < 3)
        return std::nullopt;

    std::sort(log_ratios.begin(), log_ratios.end());
    const double center = complete == 3 ? log_ratios[1] : (log_ratios[1] + log_ratios[2]) / 2.0;
    const double change = 100.0 * std::expm1(center);
    return std::isfinite(change) ? std::optional<double>{change} : std::nullopt;
}

namespace
{
/// Require a finite percentage above minus 100 so its implied ratio is positive and can be logged.
bool valid_change(const std::optional<double>& change)
{
    return change && std::isfinite(*change) && *change > -100.0;
}
}  // namespace

/// Score equal-work trials by upper-quartile log error and time per valid attempt, penalizing slow windows
/// and drift together.
std::optional<unsigned> choose_cycle_window(const std::array<CycleWindowTrials, 4>& trials)
{
    std::optional<unsigned> selected;
    double best = std::numeric_limits<double>::infinity();
    for (std::size_t i = 0; i < trials.size(); ++i)
    {
        const auto& trial = trials[i];
        if (trial.elapsed.count() <= 0)
            continue;
        std::array<double, 10> errors{};
        std::size_t valid = 0;
        for (const auto& change : trial.aa_change_percent)
            if (valid_change(change))
                errors[valid++] = std::abs(std::log1p(*change / 100.0));
        if (valid < 9)
            continue;
        // A/A should be centered on zero. Penalize drift as well as dispersion, and charge
        // slow or rejected attempts against the number of pairs available in a fixed budget.
        std::sort(errors.begin(), errors.begin() + valid);
        const double upper_quartile = errors[(3 * valid - 1) / 4];
        const double seconds = std::chrono::duration<double>(trial.elapsed).count();
        const double score = upper_quartile * std::sqrt(seconds / static_cast<double>(valid));
        if (score < best)
        {
            best = score;
            selected = cycle_window_sizes[i];
        }
    }
    return selected;
}

namespace
{
/// Keep invalid groups in the coverage denominator. Center valid log changes by median or trimmed mean
/// before returning a percentage.
std::optional<double> combine_groups(const std::vector<std::optional<double>>& group_changes, bool trim)
{
    std::vector<double> logs;
    logs.reserve(group_changes.size());
    for (const auto& change : group_changes)
        if (valid_change(change))
            logs.push_back(std::log1p(*change / 100.0));
    if (logs.empty() || group_changes.size() - logs.size() > group_changes.size() / 10)
        return std::nullopt;
    double center = 0.0;
    if (trim && logs.size() >= 10)
    {
        std::sort(logs.begin(), logs.end());
        const auto tail = logs.size() / 5;
        for (std::size_t i = tail; i < logs.size() - tail; ++i)
            center += logs[i];
        center /= static_cast<double>(logs.size() - 2 * tail);
    }
    else
        center = median(std::move(logs));
    const double result = 100.0 * std::expm1(center);
    return std::isfinite(result) && result > -100.0 ? std::optional<double>{result} : std::nullopt;
}
}  // namespace

/// Use the log median to produce one process observation while limiting the influence of extreme groups.
std::optional<double> paired_cycle_groups_percent(const std::vector<std::optional<double>>& group_changes)
{
    return combine_groups(group_changes, false);
}

/// Trim both log tails for ten or more usable groups and fall back to the log median for smaller
/// populations.
std::optional<double> trimmed_cycle_groups_percent(const std::vector<std::optional<double>>& group_changes)
{
    return combine_groups(group_changes, true);
}

/// Project the cost of doubling the latest candidate. Stop at the budget only if a finite fallback can be
/// used.
bool detail::pilot_budget_exhausted(std::chrono::steady_clock::duration elapsed,
                                    std::chrono::steady_clock::duration last_candidate,
                                    bool has_fallback) noexcept
{
    // The next step can double the work. Only stop early if all four sizes yielded a usable fallback.
    return has_fallback && elapsed + 2 * last_candidate >= std::chrono::milliseconds(500);
}

/// Compare the weakest incremental signal with empty cost, within-size spread and fit residual so a quiet
/// but tiny step cannot pass.
double detail::pilot_score(PilotSamples counts, double empty, double target)
{
    std::array<double, 4> medians{};
    double previous = empty;
    double signal = std::numeric_limits<double>::infinity();
    double spread = 0;
    for (unsigned i = 0; i < counts.size(); ++i)
    {
        auto& size = counts[i];
        std::sort(size.begin(), size.end());
        medians[i] = size[4];
        signal = std::min(signal, medians[i] - previous);
        previous = medians[i];
        spread = std::max(spread, size[7] - size[1]);
    }
    // Amortize the entire empty window even when the observed spreads are zero.
    if (signal * target < std::max(1.0, empty))
        return std::numeric_limits<double>::infinity();
    return std::max(spread / signal, relative_fit_residual(medians, batch_slope(medians, 1)));
}

/// Estimate incremental cycles per operation from all pairs of batch medians. A positive step gives each
/// difference a nonzero divisor.
double detail::batch_slope(const std::array<double, 4>& medians, unsigned step)
{
    if (!step)
        throw std::invalid_argument("cyclemeter: zero batch step");
    // Every pair of sizes gives a rise in cycles divided by a rise in operations.
    // A fixed read cost cancels in the difference. Keep all six slopes for the median.
    std::array<double, 6> slopes{};
    unsigned index = 0;
    for (unsigned i = 0; i < 4; ++i)
        for (unsigned j = i + 1; j < 4; ++j)
            slopes[index++] = (medians[j] - medians[i]) / (static_cast<double>(step) * (j - i));
    return median(slopes);
}

/// Invert the two-sided binomial tails at the requested confidence to select ranks for the median of
/// independent run slopes.
std::pair<double, double> detail::median_interval(std::vector<double> values, double confidence)
{
    if (values.size() < 9 || values.size() > 101 || !(confidence >= 0.90 && confidence <= 0.99))
        throw std::invalid_argument("cyclemeter: insufficient runs or unsupported confidence");
    std::sort(values.begin(), values.end());
    // The largest one-based rank k with 2 * P(Binomial(n, 1/2) < k) inside the budget.
    const auto n = values.size();
    double probability = std::ldexp(1.0, -static_cast<int>(n));
    double tail = probability;
    std::size_t k = 0;
    while (2 * tail <= 1 - confidence && k < n / 2)
    {
        probability *= static_cast<double>(n - k) / static_cast<double>(k + 1);
        tail += probability;
        ++k;
    }
    return {values[k - 1], values[n - k]};
}

/// Plan or reuse the step, warm the largest size and aggregate independent run estimates. Keep raw counts
/// separate from the fitted slope.
BenchmarkResult benchmark_batches(std::string_view name, const Batch& batch, const BenchmarkOptions& options)
{
    validate(options);
    BenchmarkResult result;
    result.name = name;
    result.confidence_level = options.confidence_level;
    CycleReader reader;
    result.access = reader.counters.access();
    if (result.access == CounterAccess::unavailable)
        return result;

    result.batch_step = options.fixed_batch_step ? options.fixed_batch_step
                                                 : choose_step(reader, batch, options, result.pilot_limited);
    const auto warmup = warm_cycles(reader, batch, result.batch_step);
    result.warmup_windows = warmup.windows;
    result.warmup_stable = warmup.stable;
    result.empty_before = reader.empty();
    std::mt19937 random(options.seed);
    std::vector<double> slopes, residuals, largest;
    largest.reserve(options.runs * options.samples_per_size);
    result.runs.reserve(options.runs);
    slopes.reserve(options.runs);
    residuals.reserve(options.runs);
    // Bound the rejection rate to the same runs that supply the accepted window count.
    const unsigned previous_discards = reader.discarded;
    for (unsigned i = 0; i < options.runs; ++i)
    {
        const auto& run =
            result.runs.emplace_back(measure_run(reader, batch, result.batch_step, options.samples_per_size,
                                                 random, options.retain_samples, largest));
        slopes.push_back(run.cycles_per_operation);
        residuals.push_back(run.relative_residual);
    }
    result.samples = 4 * options.samples_per_size * options.runs;
    result.discarded = reader.discarded - previous_discards;
    result.empty_after = reader.empty();
    std::sort(largest.begin(), largest.end());
    result.largest_batch_median = (largest[largest.size() / 2] + largest[(largest.size() - 1) / 2]) / 2;
    result.largest_batch_p99 = largest[largest.size() - 1 - largest.size() / 100];
    result.calibration_drift = std::abs(result.empty_after - result.empty_before);
    result.cycles_per_operation = median(slopes);
    result.interval = detail::median_interval(slopes, options.confidence_level);
    result.relative_residual = median(residuals);
    const double center = result.cycles_per_operation;
    for (double& value : slopes)
        value = std::abs(value - center);
    result.mad = median(slopes);
    if (center <= 0 || result.interval.first <= 0)
        result.quality = "below_resolution";
    else
    {
        result.relative_uncertainty =
            std::max(center - result.interval.first, result.interval.second - center) / center;
        const double budget = options.target_relative_error;
        if (!result.warmup_stable || result.discarded * 100 > result.samples + result.discarded)
            result.quality = "noisy";
        else if (result.calibration_drift > budget * center * result.batch_step)
            result.quality = "calibration_drift";
        else if (result.relative_residual > budget)
            result.quality = "nonlinear";
        else if (result.pilot_limited || result.relative_uncertainty > budget ||
                 center * result.batch_step * budget < 1)
            result.quality = "uncertain";
        else
            result.quality = "stable";
    }
    return result;
}

/// Print the quality label first and include cycle estimates only when runs exist, so unavailable access
/// cannot look like zero cost.
void BenchmarkResult::print(std::ostream& out) const
{
    out << name << "  " << quality;
    if (!runs.empty())
        out << "  " << cycles_per_operation << " cycles/op  " << confidence_level * 100 << "% CI ["
            << interval.first << ", " << interval.second << "]  MAD " << mad << "  " << runs.size()
            << " runs  batch step " << batch_step << "  calibration drift " << calibration_drift << " cycles";
    out << '\n';
}

/// Use the stream overload for console output to keep both renderings consistent.
void BenchmarkResult::print() const { print(std::cout); }
}  // namespace cyclemeter
