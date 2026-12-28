#include "native.h"

#include <array>
#include <cassert>
#include <cmath>
#include <optional>
#include <random>

namespace
{

constexpr std::size_t kGroups = 48;
constexpr std::size_t kSlots = 16;
constexpr double kAmdScale = 0.003;
constexpr double kIntelScale = 0.015;

// Pair layout "ABABABABBABABABA" with true == B. Produces four length-4
// quartets per group (slots 0-3, 4-7, 8-11, 12-15).
constexpr Order kBasePattern = {false, true,  false, true,  false, true,  false, true,
                                true,  false, true,  false, true,  false, true,  false};
constexpr Order kInvPattern = {true,  false, true,  false, true,  false, true,  false,
                               false, true,  false, true,  false, true,  false, true};

/// Returns 48 copies of the supplied 16-slot pattern so property tests can hold the label assignment fixed
/// while varying the count matrix.
std::array<Order, kGroups> orders_all(const Order& pattern)
{
    std::array<Order, kGroups> o;
    o.fill(pattern);
    return o;
}

// Deterministic jittered B/A counts: multiplicative lognormal noise so every
// slot is strictly positive and all 48 groups are fully valid.
std::array<Counts, kGroups> jittered_counts(unsigned seed, double a, double b, double sigma)
{
    std::mt19937 rng(seed);
    std::normal_distribution<double> nd(0.0, sigma);
    std::array<Counts, kGroups> c{};
    for (auto& g : c)
    {
        for (std::size_t i = 0; i < kSlots; ++i)
        {
            const double base = kBasePattern[i] ? b : a;
            g[i] = base * std::exp(nd(rng));
        }
    }
    return c;
}

/// Produces 48 count rows with every B slot set to b and every A slot to a, giving a noise-free pattern for
/// boundary tests.
std::array<Counts, kGroups> constant_counts(double a, double b)
{
    std::array<Counts, kGroups> c{};
    for (auto& g : c)
        for (std::size_t i = 0; i < kSlots; ++i)
            g[i] = kBasePattern[i] ? b : a;
    return c;
}

}  // namespace

/// Converts a percent change back into the corresponding natural log ratio so tests can compare
/// process_change outputs against expected log translations.
double log_ratio(double percent) { return std::log1p(percent / 100); }
/// Compare corrected and uncorrected estimates under asymmetric noise on B, sign reversal, scaling and
/// log shifts. Check the correction bound and rejection of insufficient coverage.
int main()
{
    // 1. Nonconstant data: score correction is a nontrivial, clipped delta
    //    relative to the Cauchy control. The 0.25*scale clip in log space is
    //    a bound on the difference between the log ratios.
    {
        const auto orders = orders_all(kBasePattern);
        const auto counts = jittered_counts(1u, 1.00, 1.02, 0.04);
        const auto control = process_change(orders, counts, kAmdScale, false);
        const auto scored = process_change(orders, counts, kAmdScale, true);
        assert(control.has_value());
        assert(scored.has_value());
        const double bound = 0.25 * kAmdScale + 1e-12;
        assert(std::fabs(log_ratio(*scored) - log_ratio(*control)) <= bound);
        assert(*scored != *control);
    }

    // 2. Asymmetric multiplicative noise on B produces a nonzero correction:
    //    both estimates remain finite.
    {
        const auto orders = orders_all(kBasePattern);
        std::mt19937 rng(7);
        std::lognormal_distribution<double> rightTail(0.0, 0.25);
        std::array<Counts, kGroups> c{};
        for (std::size_t g = 0; g < kGroups; ++g)
        {
            for (std::size_t i = 0; i < kSlots; ++i)
            {
                const double base = kBasePattern[i] ? 1.01 : 1.00;
                const double shock = kBasePattern[i] ? rightTail(rng) : 1.0;
                c[g][i] = base * shock;
            }
        }
        const auto control = process_change(orders, c, kIntelScale, false);
        const auto scored = process_change(orders, c, kIntelScale, true);
        assert(control && scored);
        assert(std::isfinite(*scored) && std::isfinite(*control));
        assert(std::fabs(*scored - *control) > 1e-12);
    }

    // 3. Flipping every label (B<->A) must negate the log ratio:
    //    log(B/A) changes sign and the symmetric (odd) score function follows.
    {
        const auto counts = jittered_counts(13u, 1.00, 1.03, 0.03);
        const auto scoredAB = process_change(orders_all(kBasePattern), counts, kAmdScale, true);
        const auto scoredBA = process_change(orders_all(kInvPattern), counts, kAmdScale, true);
        assert(scoredAB && scoredBA);
        assert(std::fabs(log_ratio(*scoredAB) + log_ratio(*scoredBA)) < 1e-9);
    }

    // 4. Multiplying every B by 1.0001 is an exact log translation: centered
    //    log(B/A) and centered mean log time are unchanged, so the frozen
    //    score correction is identical and the scored shift equals the
    //    control (pure log-center) shift to numerical precision.
    {
        const auto orders = orders_all(kBasePattern);
        const auto base = jittered_counts(21u, 1.0, 1.0, 0.03);
        auto shifted = base;
        const double f = 1.0001;
        for (auto& g : shifted)
            for (std::size_t i = 0; i < kSlots; ++i)
                if (kBasePattern[i])
                    g[i] *= f;
        const auto s1 = process_change(orders, base, kAmdScale, true);
        const auto s2 = process_change(orders, shifted, kAmdScale, true);
        const auto k1 = process_change(orders, base, kAmdScale, false);
        const auto k2 = process_change(orders, shifted, kAmdScale, false);
        assert(s1 && s2 && k1 && k2);
        assert(std::fabs(log_ratio(*s2) - log_ratio(*s1) - std::log(f)) < 1e-12);
        assert(std::fabs(log_ratio(*k2) - log_ratio(*k1) - std::log(f)) < 1e-12);
    }

    // 5. Common-scale invariance: multiplying every count (A and B) by the
    //    same factor leaves centered log(B/A) and centered mean log time
    //    untouched, hence both the center and the correction are invariant.
    {
        const auto orders = orders_all(kBasePattern);
        const auto base = jittered_counts(33u, 1.0, 1.02, 0.05);
        auto scaled = base;
        const double f = 7.5;
        for (auto& g : scaled)
            for (auto& v : g)
                v *= f;
        const auto s = process_change(orders, base, kAmdScale, true);
        const auto s_scaled = process_change(orders, scaled, kAmdScale, true);
        assert(s && s_scaled);
        assert(std::fabs(*s - *s_scaled) < 1e-9);
    }

    // 6. Quorum failure: breaking two quartets in each of five groups leaves
    //    only two complete quartets (<3) in those groups, dropping the valid
    //    group count to 43, below the 44-group threshold -> nullopt.
    {
        const auto orders = orders_all(kBasePattern);
        auto c = constant_counts(1.0, 1.02);
        for (std::size_t g = 0; g < 5; ++g)
        {
            c[g][0] = 0.0;  // invalidates quartet 0 (slots 0-3)
            c[g][1] = 0.0;
            c[g][4] = 0.0;  // invalidates quartet 1 (slots 4-7)
            c[g][5] = 0.0;
        }
        const auto scored = process_change(orders, c, kAmdScale, true);
        assert(!scored.has_value());
    }

    return 0;
}
