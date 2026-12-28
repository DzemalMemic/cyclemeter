#include <array>
#include <chrono>
#include <cmath>
#include <stdexcept>
#include <gtest/gtest.h>
#include <cyclemeter/benchmark.h>
#include <limits>
#include <optional>
#include <sstream>

namespace cyclemeter::test
{
using detail::batch_slope;
using detail::median_interval;

namespace
{
/// Helper that builds a PilotSamples fixture by filling each of the four size buckets with a prescribed
/// median count so pilot_score tests can drive the scoring logic deterministically.
detail::PilotSamples pilot_counts(const std::array<double, 4>& medians)
{
    detail::PilotSamples counts{};
    for (unsigned i = 0; i < counts.size(); ++i)
        counts[i].fill(medians[i]);
    return counts;
}
}  // namespace

// Check that the 95% median interval for the ordered values zero through eight uses endpoints one and seven
// to catch rank errors.
TEST(MedianInterval, NineValuesCoverageNinetyFivePercent)
{
    auto [lo, hi] = median_interval({0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0}, 0.95);
    EXPECT_DOUBLE_EQ(lo, 1.0);
    EXPECT_DOUBLE_EQ(hi, 7.0);
}

// Add the same fixed cost to four linear batch medians and check that their pairwise slopes recover the
// original per-operation cost.
TEST(BatchSlope, CancelsFixedCostAcrossBatchSizes)
{
    constexpr unsigned step = 10u;
    constexpr double fixed = 500.0, slope = 3.0;
    std::array<double, 4> medians{};
    for (unsigned i = 0u; i < 4u; ++i)
        medians[i] = slope * static_cast<double>((i + 1u) * step) + fixed;
    EXPECT_DOUBLE_EQ(batch_slope(medians, step), slope);
}

// Passes a step of zero to batch_slope and expects std::invalid_argument because the slope formula would
// otherwise divide by the batch size step.
TEST(BatchSlope, StepZeroThrows)
{
    EXPECT_THROW(batch_slope(std::array<double, 4>{1.0, 2.0, 3.0, 4.0}, 0u), std::invalid_argument);
}

// Confirms pilot_score reports a value near the target when the ramp barely covers one cycle per sample and
// tracks the empty-window-to-signal ratio when medians exceed overhead by a known factor.
TEST(PilotScore, SignalMustCoverOneCycleAndTheEmptyWindow)
{
    const auto small = pilot_counts({4, 8, 12, 16});
    EXPECT_LE(detail::pilot_score(small, 0, 0.25), 0.25);
    EXPECT_GT(detail::pilot_score(small, 0, 0.249), 0.249);
    const auto with_overhead = pilot_counts({10080, 20080, 30080, 40080});
    EXPECT_GT(detail::pilot_score(with_overhead, 80, 0.001), 0.001);
    EXPECT_LE(detail::pilot_score(with_overhead, 80, 0.008), 0.008);
}

// Starts from a clean linear ramp and shows that single-sample bumps at the second size stay within budget
// while a two-sample bump or a flat second group exceeds the target.
TEST(PilotScore, FlatFirstSizeCannotHideNoiseOrLackOfGrowthAtSecondSize)
{
    auto counts = pilot_counts({10000, 20000, 30000, 40000});
    EXPECT_LE(detail::pilot_score(counts, 0, 0.001), 0.001);
    counts[1][0] += 11;
    EXPECT_LE(detail::pilot_score(counts, 0, 0.001), 0.001);
    counts[1][1] += 11;
    EXPECT_GT(detail::pilot_score(counts, 0, 0.001), 0.001);
    counts[1].fill(10000);
    EXPECT_GT(detail::pilot_score(counts, 0, 0.001), 0.001);
}

// A step whose signal cannot cover the empty cost at the target precision scores infinity. With enough
// signal, perturb two readings at the second size to check the spread-to-signal ratio.
TEST(PilotScore, DistinguishesNoisyStepsFromInsufficientSignal)
{
    const auto small = pilot_counts({10080, 20080, 30080, 40080});
    EXPECT_EQ(detail::pilot_score(small, 80, 0.001), std::numeric_limits<double>::infinity());
    auto counts = pilot_counts({100080, 200080, 300080, 400080});
    counts[1][3] += 250;
    counts[1][4] += 250;
    EXPECT_DOUBLE_EQ(detail::pilot_score(counts, 80, 0.001), 0.0025);
    counts = pilot_counts({200080, 400080, 600080, 800080});
    counts[1][3] += 1000;
    counts[1][4] += 1000;
    EXPECT_DOUBLE_EQ(detail::pilot_score(counts, 80, 0.001), 0.005);
}

// Confirms pilot_score returns zero on a clean linear ramp, infinity when a middle size plateaus, and
// values above the target when the final size breaks linearity or carries extra noise.
TEST(PilotScore, ChecksGrowthAndNoiseAtTheLargerSizes)
{
    constexpr double empty = 20;
    constexpr double target = 0.01;
    const auto linear = pilot_counts({10020, 20020, 30020, 40020});
    EXPECT_DOUBLE_EQ(detail::pilot_score(linear, empty, target), 0);

    auto nonlinear = linear;
    nonlinear[3].fill(43020);
    EXPECT_GT(detail::pilot_score(nonlinear, empty, target), target);

    auto plateau = linear;
    plateau[2] = plateau[1];
    EXPECT_EQ(detail::pilot_score(plateau, empty, target), std::numeric_limits<double>::infinity());

    auto noisy = linear;
    noisy[3][0] += 200;
    noisy[3][1] += 200;
    EXPECT_GT(detail::pilot_score(noisy, empty, target), target);
}

// With a 100 ms candidate, the next step projects another 200 ms. At 300 ms elapsed the projection
// reaches the 500 ms budget. Early stopping also requires a finite fallback.
TEST(PilotBudget, StopsAtTheProjectedLimitOnlyWithAFallback)
{
    using namespace std::chrono_literals;
    EXPECT_FALSE(detail::pilot_budget_exhausted(299ms, 100ms, true));
    EXPECT_TRUE(detail::pilot_budget_exhausted(300ms, 100ms, true));
    EXPECT_TRUE(detail::pilot_budget_exhausted(400ms, 100ms, true));
    EXPECT_FALSE(detail::pilot_budget_exhausted(400ms, 100ms, false));
}

// Throws from the first callback invocation and asserts the size equals max_batch_size 4, showing
// benchmark_batches warms the largest configured batch before beginning the automatic pilot sweep.
TEST(BenchmarkBatches, WarmsLargestBatchBeforeTheAutomaticPilot)
{
    /// Sentinel exception that carries the batch size seen on the first callback invocation so the test can
    /// inspect which size benchmark_batches picked for the warm-up pass.
    struct FirstBatch
    {
        unsigned size;
    };
    BenchmarkOptions options;
    options.max_batch_size = 4;
    try
    {
        const auto result =
            // Throw with the first requested batch size to expose the initial warmup choice before
            // later trials run.
            benchmark_batches("warmup order", [](unsigned size) { throw FirstBatch{size}; }, options);
        EXPECT_EQ(result.access, CounterAccess::unavailable);
        EXPECT_TRUE(result.runs.empty());
    }
    catch (const FirstBatch& first)
    {
        EXPECT_EQ(first.size, 4U);
    }
}

// Counts how many times size one is visited before size two first appears and expects at least four,
// matching one conditioning call plus three accepted samples per pilot size.
TEST(BenchmarkBatches, SamplesEachPilotSizeInGroupsOfThree)
{
    /// Sentinel exception that ferries the number of size-one invocations observed when the pilot first
    /// advances to size two, letting the test verify conditioning and sampling counts.
    struct FirstVisit
    {
        unsigned calls;
    };
    BenchmarkOptions options;
    options.max_batch_size = 4;
    unsigned calls = 0;
    try
    {
        // Count size-one visits and stop at the first size-two visit to check how many conditioning
        // and measurement calls the pilot made.
        const auto result = benchmark_batches(
            "pilot visit",
            [&](unsigned size)
            {
                if (size == 1)
                    ++calls;
                else if (size == 2)
                    throw FirstVisit{calls};
            },
            options);
        EXPECT_EQ(result.access, CounterAccess::unavailable);
        EXPECT_EQ(calls, 0U);
    }
    catch (const FirstVisit& visit)
    {
        // One conditioning call and three accepted samples. Interrupted reads may retry the callback.
        EXPECT_GE(visit.calls, 4U);
    }
}

// Sets runs to zero and expects benchmark_batches to reject the options with std::invalid_argument without
// ever calling the user callback.
TEST(BenchmarkBatches, InvalidOptionsRejectedBeforeCallback)
{
    bool called = false;
    BenchmarkOptions opts;
    opts.runs = 0u;
    // Set a flag if validation invokes the workload so the test can detect premature execution.
    EXPECT_THROW(benchmark_batches("test", [&](unsigned) { called = true; }, opts), std::invalid_argument);
    EXPECT_FALSE(called);
}

// Walks through NaN target error, degenerate confidence 1, too-small max_batch_size, mismatched fixed step,
// and oversized samples_per_size and expects each to throw before any work callback runs.
TEST(BenchmarkBatches, InvalidLimitsAndNonFiniteTargetsCannotRunWork)
{
    // Require invalid options to throw before invoking the callback. An unexpected invocation fails the
    // test independently.
    auto check = [](BenchmarkOptions options)
    {
        // Fail the test immediately if invalid benchmark options reach user work.
        EXPECT_THROW(
            benchmark("bad", [] { ADD_FAILURE() << "unexpected work"; }, options), std::invalid_argument);
    };
    BenchmarkOptions options;
    options.target_relative_error = std::numeric_limits<double>::quiet_NaN();
    check(options);
    options = {};
    options.confidence_level = 1;
    check(options);
    options = {};
    options.max_batch_size = 3;
    check(options);
    options.max_batch_size = 8;
    options.fixed_batch_step = 3;
    check(options);
    options = {};
    options.samples_per_size = 1001;
    check(options);
}

// With a fixed step the warm-up only runs at the largest size, so smaller-size callbacks total runs times
// three visits times samples_per_size plus two conditioning samples, and retained largest-size samples set
// largest_batch_p99.
TEST(BenchmarkBatches, ConditionsEachFullAndPartialVisitWithoutDroppingTheTail)
{
    BenchmarkOptions options;
    options.fixed_batch_step = 16;
    options.runs = 9;
    options.samples_per_size = 17;
    options.retain_samples = true;
    unsigned smaller_calls = 0;
    volatile unsigned value = 0;
    // Count visits below the warmup size separately while executing the requested batch to check
    // conditioning and sample accounting.
    const auto report = benchmark_batches(
        "visits",
        [&](unsigned size)
        {
            // With a fixed step, only the largest size is used during warm-up.
            if (size < 4 * options.fixed_batch_step)
                ++smaller_calls;
            for (unsigned i = 0; i < size; ++i)
                value = value * 3 + i;
        },
        options);
    if (report.access == CounterAccess::unavailable)
    {
        EXPECT_EQ(smaller_calls, 0U);
        return;
    }
    const unsigned expected = options.runs * 3 * (options.samples_per_size + 2);
    EXPECT_GE(smaller_calls, expected);
    EXPECT_LE(smaller_calls, expected + report.discarded);
    ASSERT_EQ(report.runs.size(), options.runs);
    std::vector<double> largest;
    for (const auto& run : report.runs)
    {
        for (const auto& counts : run.raw_cycles)
            ASSERT_EQ(counts.size(), options.samples_per_size);
        largest.insert(largest.end(), run.raw_cycles.back().begin(), run.raw_cycles.back().end());
    }
    std::sort(largest.begin(), largest.end());
    ASSERT_EQ(largest.size(), 153U);
    EXPECT_DOUBLE_EQ(report.largest_batch_p99, largest[151]);
}

// Validates a fully retained fixed-step run and an automatic pilot run, checking sample counts, retained
// group sizes, p99 ordering, interval containment, and the pilot_limited flag when the error target is
// unreachable.
TEST(BenchmarkBatches, RetainsEveryAcceptedSizeOrReportsUnavailableWithoutRunningWork)
{
    BenchmarkOptions options;
    options.max_batch_size = 64;
    options.fixed_batch_step = 16;
    options.runs = 9;
    options.samples_per_size = 13;
    options.retain_samples = true;
    unsigned calls = 0;
    volatile unsigned value = 0;
    // Count calls and enforce the 64-operation limit inside the callback so any oversized trial fails
    // at its point of use.
    const auto report = benchmark_batches(
        "bounded",
        [&](unsigned size)
        {
            ++calls;
            EXPECT_LE(size, 64U);
            for (unsigned i = 0; i < size; ++i)
                value = value * 3 + i;
        },
        options);
    std::ostringstream output;
    report.print(output);
    EXPECT_NE(output.str().find("bounded"), std::string::npos);
    if (report.access == CounterAccess::unavailable)
    {
        EXPECT_EQ(report.quality, "unavailable");
        EXPECT_EQ(calls, 0U);
        EXPECT_TRUE(report.runs.empty());
        return;
    }
    ASSERT_EQ(report.runs.size(), 9U);
    EXPECT_EQ(report.samples, 468U);
    EXPECT_GE(calls, report.samples);
    EXPECT_EQ(report.batch_step, 16U);
    for (const auto& run : report.runs)
        for (const auto& group : run.raw_cycles)
            EXPECT_EQ(group.size(), 13U);
    EXPECT_FALSE(report.pilot_limited);
    std::vector<double> largest;
    for (const auto& run : report.runs)
        largest.insert(largest.end(), run.raw_cycles.back().begin(), run.raw_cycles.back().end());
    std::sort(largest.begin(), largest.end());
    EXPECT_DOUBLE_EQ(report.largest_batch_median, largest[largest.size() / 2]);
    EXPECT_DOUBLE_EQ(report.largest_batch_p99, largest[(99 * largest.size() + 99) / 100 - 1]);
    EXPECT_LE(report.interval.first, report.cycles_per_operation);
    EXPECT_LE(report.cycles_per_operation, report.interval.second);
    // Throw during a workload to test exception propagation through the benchmark adapter.
    EXPECT_THROW(benchmark("throws", [] { throw std::logic_error("stop"); }, options), std::logic_error);
    options.fixed_batch_step = 0;
    options.retain_samples = false;
    options.target_relative_error = 1e-24;
    options.max_batch_size = 23;
    // Update a volatile recurrence so automatic planning has observable work after the preceding
    // exception.
    const auto automatic = benchmark("auto", [&] { value = value * 3 + 1; }, options);
    ASSERT_FALSE(automatic.runs.empty());
    EXPECT_EQ(automatic.batch_step, 5U);
    EXPECT_TRUE(automatic.pilot_limited);
    EXPECT_NE(automatic.quality, "stable");
    EXPECT_GE(automatic.largest_batch_p99, automatic.largest_batch_median);
    EXPECT_TRUE(automatic.runs.front().raw_cycles.front().empty());
}

// Supplies a BAAB quartet of cycles 2, 1, 1, 2 where the outer measurements are the B baseline, so B over A
// equals 2 and the paired change is +100 percent.
TEST(PairedCycleChangePercent, BaabTreatsOuterMeasurementsAsB)
{
    const std::array<std::optional<double>, 4> cycles{2.0, 1.0, 1.0, 2.0};
    const CycleQuartet q{CycleQuartetOrder::baab, cycles};
    const std::array<CycleQuartet, 4> quartets{q, q, q, q};

    const auto result = paired_cycle_change_percent(quartets);

    ASSERT_TRUE(result.has_value());
    EXPECT_NEAR(*result, 100.0, 1e-9);
}

// Builds four quartets where only two are fully valid and the other two carry a nullopt or a zero cycle, so
// paired_cycle_change_percent falls below the three-quartet minimum and returns nullopt.
TEST(PairedCycleChangePercent, RejectsMeasurementWithOnlyTwoCompleteQuartets)
{
    const CycleQuartet valid{CycleQuartetOrder::abba,
                             std::array<std::optional<double>, 4>{1.0, 2.0, 2.0, 1.0}};

    const CycleQuartet has_nullopt_cycle{CycleQuartetOrder::abba,
                                         std::array<std::optional<double>, 4>{std::nullopt, 2.0, 2.0, 1.0}};

    const CycleQuartet has_zero_cycle{CycleQuartetOrder::abba,
                                      std::array<std::optional<double>, 4>{0.0, 2.0, 2.0, 1.0}};

    const std::array<CycleQuartet, 4> quartets{valid, valid, has_nullopt_cycle, has_zero_cycle};

    const auto result = paired_cycle_change_percent(quartets);

    EXPECT_FALSE(result.has_value());
}

// Feeds quartets spanning cycle magnitudes from 1e4 to 1e10 under both orderings and expects the log-scale
// median to produce about 0.005 percent, showing magnitude cancels inside each quartet before aggregation.
TEST(PairedCycleChangePercent, TakesMedianOnTheLogScaleAcrossBothOrders)
{
    const std::array<CycleQuartet, 4> quartets{{
        {CycleQuartetOrder::abba, {10000.0, 10001.0, 10001.0, 10000.0}},
        {CycleQuartetOrder::baab, {1e8, 1e9, 1e9, 1e8}},
        {CycleQuartetOrder::abba, {10000.0, 10000.0, 10000.0, 10000.0}},
        {CycleQuartetOrder::baab, {1e10, 1e9, 1e9, 1e10}},
    }};

    const auto result = paired_cycle_change_percent(quartets);
    ASSERT_TRUE(result.has_value());
    EXPECT_NEAR(*result, 0.00499987500624961, 1e-12);
}

// Supplies four quartets where one is spoiled by an infinite cycle, leaving three complete quartets whose
// log-scale median change is one basis point.
TEST(PairedCycleChangePercent, EstimatesOneBasisPointFromThreeCompleteQuartets)
{
    const std::array<CycleQuartet, 4> quartets{{
        {CycleQuartetOrder::baab, {10002.0, 10000.0, 10000.0, 10002.0}},
        {CycleQuartetOrder::abba, {10000.0, 10000.0, 10000.0, 10000.0}},
        {CycleQuartetOrder::abba, {10000.0, 10001.0, 10001.0, 10000.0}},
        {CycleQuartetOrder::baab, {10001.0, std::numeric_limits<double>::infinity(), 10000.0, 10001.0}},
    }};

    const auto result = paired_cycle_change_percent(quartets);
    ASSERT_TRUE(result.has_value());
    EXPECT_NEAR(*result, 0.01, 1e-12);
}

// Fills every trial with identical noise and elapsed time and expects choose_cycle_window to break the tie
// by picking the shortest window size 1.
TEST(CycleWindow, PicksShortestEligibleOnTie)
{
    std::array<CycleWindowTrials, 4> trials{};
    for (auto& trial : trials)
    {
        trial.aa_change_percent.fill(1.0);
        trial.elapsed = std::chrono::milliseconds(10);
    }
    const auto choice = choose_cycle_window(trials);
    ASSERT_TRUE(choice.has_value());
    EXPECT_EQ(*choice, 1U);  // size 1, shortest, wins the tie
}

// Makes size 4 the only quiet trial while the rest share louder A/A noise, and expects choose_cycle_window
// to pick size 4 as the quieter window.
TEST(CycleWindow, PrefersQuieterWindowOverLouderOnes)
{
    std::array<CycleWindowTrials, 4> trials{};
    for (auto& trial : trials)
    {
        trial.aa_change_percent.fill(5.0);
        trial.elapsed = std::chrono::milliseconds(10);
    }
    trials[1].aa_change_percent.fill(0.25);  // size 4 is the quiet one
    const auto choice = choose_cycle_window(trials);
    ASSERT_TRUE(choice.has_value());
    EXPECT_EQ(*choice, 4U);
}

// Supply missing A/A readings or zero elapsed time and check that selection returns an empty optional when
// no window is eligible.
TEST(CycleWindow, NoEligibleTrialsReturnNullopt)
{
    std::array<CycleWindowTrials, 4> trials{};
    for (auto& trial : trials)
    {
        trial.aa_change_percent.fill(std::nullopt);
        trial.elapsed = std::chrono::milliseconds(10);
    }
    EXPECT_FALSE(choose_cycle_window(trials).has_value());

    // Zero elapsed is also ineligible even with full A/A coverage.
    std::array<CycleWindowTrials, 4> stopped{};
    for (auto& trial : stopped)
    {
        trial.aa_change_percent.fill(0.1);
        trial.elapsed = std::chrono::nanoseconds(0);
    }
    EXPECT_FALSE(choose_cycle_window(stopped).has_value());
}

// A missing value and a -100% change leave size 1 with only eight valid trials. Size 4 loses one reading
// to infinity but still qualifies with nine. Its smaller changes outweigh its extra cost per valid
// trial.
TEST(CycleWindow, RejectsWindowsBelowNinetyPercentValid)
{
    std::array<CycleWindowTrials, 4> trials{};
    for (auto& trial : trials)
    {
        trial.aa_change_percent.fill(1.0);
        trial.elapsed = std::chrono::milliseconds(10);
    }
    // Size 1 only has 8/10 usable A/A trials: one missing, one at -100%.
    trials[0].aa_change_percent[0] = std::nullopt;
    trials[0].aa_change_percent[1] = -100.0;
    trials[1].aa_change_percent.fill(0.5);
    trials[1].aa_change_percent[2] = std::numeric_limits<double>::infinity();
    const auto choice = choose_cycle_window(trials);
    ASSERT_TRUE(choice.has_value());
    EXPECT_EQ(*choice, 4U);
}

// Averages 0 and 44 percent on the log scale and back-transforms to 20 percent, demonstrating geometric
// aggregation across paired cycle groups.
TEST(PairedCycleGroups, MedianBackTransformedToPercent)
{
    const auto value = paired_cycle_groups_percent({0.0, 44.0});
    ASSERT_TRUE(value.has_value());
    EXPECT_NEAR(*value, 20.0, 1e-9);
}

// Empty input, a sample set with two invalid entries out of ten, and a vector saturated at the minus 100
// percent floor each yield nullopt because they fail validity, coverage, or finiteness checks.
TEST(PairedCycleGroups, EmptyAndSparseAndSaturatedAreInvalid)
{
    EXPECT_FALSE(paired_cycle_groups_percent({}).has_value());

    std::vector<std::optional<double>> sparse(10, std::optional<double>(5.0));
    sparse[0] = std::nullopt;
    ASSERT_TRUE(paired_cycle_groups_percent(sparse));
    sparse[1] = std::numeric_limits<double>::quiet_NaN();  // only 8/10 valid
    EXPECT_FALSE(paired_cycle_groups_percent(sparse).has_value());

    std::vector<std::optional<double>> at_floor{-100.0, -100.0, -100.0};
    EXPECT_FALSE(paired_cycle_groups_percent(at_floor).has_value());
}

// Trial 0 spends ten times the pilot time while trial 1 is cheaper but noisier, and the choice stays on
// size 4 until trial 1 gains a third outlier that moves its upper quartile.
TEST(CycleWindow, ChargesPilotTimeAndUsesUpperQuartile)
{
    std::array<CycleWindowTrials, 4> trials{};
    trials[0].elapsed = std::chrono::milliseconds(100);
    trials[0].aa_change_percent.fill(0.5);
    trials[1].elapsed = std::chrono::milliseconds(10);
    trials[1].aa_change_percent.fill(1.0);
    EXPECT_EQ(choose_cycle_window(trials), 4U);
    trials[1].aa_change_percent[0] = 20.0;
    trials[1].aa_change_percent[1] = -20.0;
    EXPECT_EQ(choose_cycle_window(trials), 4U);
    trials[1].aa_change_percent[2] = 20.0;
    EXPECT_EQ(choose_cycle_window(trials), 1U);
}

// With only two samples the trimmed estimator falls back to the plain log-median path, so
// trimmed_cycle_groups_percent agrees with paired_cycle_groups_percent and returns 20 percent.
TEST(TrimmedCycleGroups, FallsBackToLogMedianBelowTen)
{
    // Below 10 valid samples the trimmed variant must match the untrimmed median.
    const auto v = trimmed_cycle_groups_percent({0.0, 44.0});
    ASSERT_TRUE(v.has_value());
    EXPECT_NEAR(*v, 20.0, 1e-9);
    EXPECT_EQ(trimmed_cycle_groups_percent({0.0, 44.0}), paired_cycle_groups_percent({0.0, 44.0}));
}

// Six zeros and four +100 percent samples have median zero, but trimming two from each tail leaves four
// zeros and two +100 percent values whose log-mean back-transforms to 2^(1/3) minus 1.
TEST(TrimmedCycleGroups, SymmetricTrimIgnoresAsymmetricTails)
{
    // 6 zeros + 4 at +100%. Median=0, but symmetric floor(10/5)=2 trim keeps
    // 4 zeros + 2*log(2), so the trimmed back-transform is 2^(1/3)-1.
    std::vector<std::optional<double>> v(6, 0.0);
    v.insert(v.end(), 4, 100.0);
    const auto trimmed = trimmed_cycle_groups_percent(v);
    const auto median_v = paired_cycle_groups_percent(v);
    ASSERT_TRUE(trimmed.has_value());
    ASSERT_TRUE(median_v.has_value());
    EXPECT_NEAR(*median_v, 0.0, 1e-12);
    EXPECT_NEAR(*trimmed, 100.0 * (std::exp(std::log(2.0) / 3.0) - 1.0), 1e-9);
}

// Validates signed symmetric trimming, the ten-sample coverage boundary that reverts to the plain median,
// and the sub-90-percent, empty, and saturated inputs that must return nullopt.
TEST(TrimmedCycleGroups, HandlesBothSignsAndCoverageBoundary)
{
    std::vector<std::optional<double>> v{-50.0, -50.0, -25.0, 0.0, 0.0, 0.0, 0.0, 25.0, 50.0, 50.0};
    const auto a = trimmed_cycle_groups_percent(v);
    ASSERT_TRUE(a.has_value());
    const double expected = 100.0 * std::expm1((std::log(0.75) + std::log(1.25)) / 6.0);
    EXPECT_NEAR(*a, expected, 1e-9);
    EXPECT_LT(*a, 0.0);  // negative-leaning after symmetric trim

    v[0] = std::nullopt;  // 9/10 valid -> drops below ten, falls back to median
    const auto fallback = trimmed_cycle_groups_percent(v);
    ASSERT_TRUE(fallback.has_value());
    EXPECT_NEAR(*fallback, 0.0, 1e-9);

    v[1] = std::numeric_limits<double>::quiet_NaN();  // 8/10 valid -> <90%
    EXPECT_FALSE(trimmed_cycle_groups_percent(v).has_value());
    EXPECT_FALSE(trimmed_cycle_groups_percent({}).has_value());
    EXPECT_FALSE(trimmed_cycle_groups_percent({-100.0, -101.0}).has_value());
}

// Shifting every sample by one basis point shifts the trimmed group estimate by the same basis point,
// confirming the statistic preserves uniform additive translations on the log scale.
TEST(TrimmedCycleGroups, UniformBasisPointShiftPropagates)
{
    std::vector<std::optional<double>> base(10, 0.0);
    std::vector<std::optional<double>> shifted(10, 0.01);
    const auto b = trimmed_cycle_groups_percent(base);
    const auto s = trimmed_cycle_groups_percent(shifted);
    ASSERT_TRUE(b.has_value());
    ASSERT_TRUE(s.has_value());
    EXPECT_NEAR(*b, 0.0, 1e-12);
    EXPECT_NEAR(*s, 0.01, 1e-9);
}
}  // namespace cyclemeter::test
