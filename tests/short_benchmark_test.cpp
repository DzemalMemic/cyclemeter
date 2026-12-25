#include <array>
#include <chrono>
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
detail::PilotSamples pilot_counts(const std::array<double, 4>& medians)
{
    detail::PilotSamples counts{};
    for (unsigned i = 0; i < counts.size(); ++i)
        counts[i].fill(medians[i]);
    return counts;
}
}  // namespace

TEST(MedianInterval, NineValuesCoverageNinetyFivePercent)
{
    auto [lo, hi] = median_interval({0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0}, 0.95);
    EXPECT_DOUBLE_EQ(lo, 1.0);
    EXPECT_DOUBLE_EQ(hi, 7.0);
}

TEST(BatchSlope, CancelsFixedCostAcrossBatchSizes)
{
    constexpr unsigned step = 10u;
    constexpr double fixed = 500.0, slope = 3.0;
    std::array<double, 4> medians{};
    for (unsigned i = 0u; i < 4u; ++i)
        medians[i] = slope * static_cast<double>((i + 1u) * step) + fixed;
    EXPECT_DOUBLE_EQ(batch_slope(medians, step), slope);
}

TEST(BatchSlope, StepZeroThrows)
{
    EXPECT_THROW(batch_slope(std::array<double, 4>{1.0, 2.0, 3.0, 4.0}, 0u), std::invalid_argument);
}

TEST(PilotScore, SignalMustCoverOneCycleAndTheEmptyWindow)
{
    const auto small = pilot_counts({4, 8, 12, 16});
    EXPECT_LE(detail::pilot_score(small, 0, 0.25), 0.25);
    EXPECT_GT(detail::pilot_score(small, 0, 0.249), 0.249);
    const auto with_overhead = pilot_counts({10080, 20080, 30080, 40080});
    EXPECT_GT(detail::pilot_score(with_overhead, 80, 0.001), 0.001);
    EXPECT_LE(detail::pilot_score(with_overhead, 80, 0.008), 0.008);
}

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

TEST(PilotBudget, StopsAtTheProjectedLimitOnlyWithAFallback)
{
    using namespace std::chrono_literals;
    EXPECT_FALSE(detail::pilot_budget_exhausted(299ms, 100ms, true));
    EXPECT_TRUE(detail::pilot_budget_exhausted(300ms, 100ms, true));
    EXPECT_TRUE(detail::pilot_budget_exhausted(400ms, 100ms, true));
    EXPECT_FALSE(detail::pilot_budget_exhausted(400ms, 100ms, false));
}

TEST(BenchmarkBatches, WarmsLargestBatchBeforeTheAutomaticPilot)
{
    struct FirstBatch
    {
        unsigned size;
    };
    BenchmarkOptions options;
    options.max_batch_size = 4;
    try
    {
        const auto result =
            benchmark_batches("warmup order", [](unsigned size) { throw FirstBatch{size}; }, options);
        EXPECT_EQ(result.access, CounterAccess::unavailable);
        EXPECT_TRUE(result.runs.empty());
    }
    catch (const FirstBatch& first)
    {
        EXPECT_EQ(first.size, 4U);
    }
}

TEST(BenchmarkBatches, SamplesEachPilotSizeInGroupsOfThree)
{
    struct FirstVisit
    {
        unsigned calls;
    };
    BenchmarkOptions options;
    options.max_batch_size = 4;
    unsigned calls = 0;
    try
    {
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

TEST(BenchmarkBatches, InvalidOptionsRejectedBeforeCallback)
{
    bool called = false;
    BenchmarkOptions opts;
    opts.runs = 0u;
    EXPECT_THROW(benchmark_batches("test", [&](unsigned) { called = true; }, opts), std::invalid_argument);
    EXPECT_FALSE(called);
}

TEST(BenchmarkBatches, InvalidLimitsAndNonFiniteTargetsCannotRunWork)
{
    auto check = [](BenchmarkOptions options)
    {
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

TEST(BenchmarkBatches, ConditionsEachFullAndPartialVisitWithoutDroppingTheTail)
{
    BenchmarkOptions options;
    options.fixed_batch_step = 16;
    options.runs = 9;
    options.samples_per_size = 17;
    options.retain_samples = true;
    unsigned smaller_calls = 0;
    volatile unsigned value = 0;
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
    EXPECT_THROW(benchmark("throws", [] { throw std::logic_error("stop"); }, options), std::logic_error);
    options.fixed_batch_step = 0;
    options.retain_samples = false;
    options.target_relative_error = 1e-24;
    options.max_batch_size = 23;
    const auto automatic = benchmark("auto", [&] { value = value * 3 + 1; }, options);
    ASSERT_FALSE(automatic.runs.empty());
    EXPECT_EQ(automatic.batch_step, 5U);
    EXPECT_TRUE(automatic.pilot_limited);
    EXPECT_NE(automatic.quality, "stable");
    EXPECT_GE(automatic.largest_batch_p99, automatic.largest_batch_median);
    EXPECT_TRUE(automatic.runs.front().raw_cycles.front().empty());
}

TEST(PairedCycleChangePercent, BaabTreatsOuterMeasurementsAsB)
{
    const std::array<std::optional<double>, 4> cycles{2.0, 1.0, 1.0, 2.0};
    const CycleQuartet q{CycleQuartetOrder::baab, cycles};
    const std::array<CycleQuartet, 4> quartets{q, q, q, q};

    const auto result = paired_cycle_change_percent(quartets);

    ASSERT_TRUE(result.has_value());
    EXPECT_NEAR(*result, 100.0, 1e-9);
}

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

TEST(PairedCycleGroups, MedianBackTransformedToPercent)
{
    const auto value = paired_cycle_groups_percent({0.0, 44.0});
    ASSERT_TRUE(value.has_value());
    EXPECT_NEAR(*value, 20.0, 1e-9);
}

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
}  // namespace cyclemeter::test
