// Test process_change on the mirrored 16-window schedule.
#include "native.h"
#include <array>
#include <cassert>
#include <cmath>

using Order = std::array<bool, 16>;
using Counts = std::array<double, 16>;

// Spec schedule: ABABABABBABABABA  (true = B).
static constexpr Order kSched = {false, true,  false, true,  false, true,  false, true,
                                 true,  false, true,  false, true,  false, true,  false};

/// Repeat the mirrored 16-window schedule or its complement in all 48 groups to control the sign of the
/// comparison.
static std::array<Order, 48> make_orders(bool complement = false)
{
    std::array<Order, 48> o{};
    for (auto& g : o)
        for (int i = 0; i < 16; ++i)
            g[i] = complement ? !kSched[i] : kSched[i];
    return o;
}
/// Returns 48 count groups all filled with the same positive value so tests can start from a perfectly flat
/// baseline before applying targeted perturbations.
static std::array<Counts, 48> make_counts(double v = 1.0)
{
    std::array<Counts, 48> c{};
    for (auto& g : c)
        g.fill(v);
    return c;
}

/// Check process_change with flat and varying baselines, B scaling, sign reversal and the 43/44 group
/// boundary. One invalid quartet containing NaN can be skipped. A zero scale or another invalid quartet
/// containing infinity leaves no estimate.
int main()
{
    auto orders = make_orders();
    auto counts = make_counts();

    // Constant counts -> zero log effect under either scale.
    for (double s : {0.003, 0.015})
    {
        auto r = process_change(orders, counts, s);
        assert(r && std::abs(*r) < 1e-12);
    }

    // Scaling every B-slot by 1.0001 translates to exactly log(1.0001).
    auto cB = counts;
    for (int g = 0; g < 48; ++g)
        for (int i = 0; i < 16; ++i)
            if (orders[g][i])
                cB[g][i] *= 1.0001;
    const double expect = std::log(1.0001);
    auto r1 = process_change(orders, cB, 0.003);
    assert(r1 && std::abs(std::log1p(*r1 / 100.0) - expect) < 1e-9);

    // Sign swap: scaling A-slots instead yields the negated log ratio.
    auto cA = counts;
    for (int g = 0; g < 48; ++g)
        for (int i = 0; i < 16; ++i)
            if (!orders[g][i])
                cA[g][i] *= 1.0001;
    auto r2 = process_change(orders, cA, 0.015);
    assert(r2 && std::abs(std::log1p(*r2 / 100.0) + expect) < 1e-9);

    // Complement schedule flips A/B physical roles -> negated log ratio.
    auto r3 = process_change(make_orders(true), cB, 0.003);
    assert(r3 && std::abs(std::log1p(*r3 / 100.0) + expect) < 1e-9);

    // Exactly 43 valid groups (five fully invalid) -> nullopt.
    auto c43 = cB;
    for (int g = 0; g < 5; ++g)
        for (auto& v : c43[g])
            v = -1.0;
    assert(!process_change(orders, c43, 0.003).has_value());

    // Exactly 44 valid groups (four fully invalid) -> accepted boundary.
    auto c44 = cB;
    for (int g = 0; g < 4; ++g)
        for (auto& v : c44[g])
            v = 0.0;
    assert(process_change(orders, c44, 0.003).has_value());

    // Invalid quartet (zero) plus extreme adjacent value: quartet skipped.
    auto cInv = cB;
    cInv[7][0] = 0.0;
    cInv[7][1] = 1e300;
    auto r5 = process_change(orders, cInv, 0.015);
    assert(r5 && std::isfinite(*r5) && std::abs(*r5 - 0.01) < 1e-10);

    // Nonconstant baseline: scaling B still shifts the aggregate upward.
    auto cNC = counts;
    for (int g = 0; g < 48; ++g)
        for (int i = 0; i < 16; ++i)
            cNC[g][i] = 1.0 + 0.01 * ((g + i) % 7);
    auto rNCa = process_change(orders, cNC, 0.015);
    auto cNC2 = cNC;
    for (int g = 0; g < 48; ++g)
        for (int i = 0; i < 16; ++i)
            if (orders[g][i])
                cNC2[g][i] *= 1.0001;
    auto rNCb = process_change(orders, cNC2, 0.015);
    assert(rNCa && rNCb && std::abs(std::log1p(*rNCb / 100.0) - std::log1p(*rNCa / 100.0) - expect) < 1e-12);
    for (auto& g : cInv)
    {
        g[0] = NAN;
        g[1] = 1e12;
    }
    assert(std::abs(process_change(orders, cInv, .003).value() - .01) < 1e-10);
    assert(!process_change(orders, cInv, 0.0));
    for (auto& g : cInv)
        g[4] = INFINITY;
    assert(!process_change(orders, cInv, .003));
}
