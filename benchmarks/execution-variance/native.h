#pragma once
#include <algorithm>
#include <array>
#include <cmath>
#include <optional>

using Order = std::array<bool, 16>;
using Counts = std::array<double, 16>;

// Frozen from schedule study sessions 1-3, A/A only. No fit on measured A/B data.
using Coefficients = std::array<double, 15>;
constexpr Coefficients intel = {
    -2.039026035231901, 18.212675368809233, -8.20337827827498,  -1.0076049167006245, -26.324975787527467,
    9.816759771928893,  6.676176184656344,  21.975876263088477, -9.074112908599034,  -4.064092339396776,
    -11.72787767282931, 6.985998229430204,  0.9833504259644359, 3.2830069702491413,  -2.3988316263496703};
constexpr Coefficients amd = {
    10.28585407073877,   10.267900198413683, 21.08013274620742,  -15.17341671070144, -18.614521298178023,
    -21.584009940273653, 14.334401375891634, 19.542346696394503, -5.632957089053604, -6.540782990493393,
    -16.287957049200703, 23.349580353078263, 1.8138348779032456, 4.715488259034547,  -8.089673856744389};

/// Apply frozen coefficients selected by scale across five kernel radii. Multiply the residual by a
/// nonnegative weight for the caller's score correction.
inline double adjustment(double residual, double pair_deviation, double scale)
{
    const auto& weights = scale == .003 ? amd : intel;
    // Downweight large normalized deviations with the Cauchy kernel shared by the pair and residual terms.
    const auto kernel = [](double x) { return 1 / (1 + x * x); };
    const double slow = kernel(std::max(0., pair_deviation) / .005);
    const double shifted = kernel(std::max(0., pair_deviation + .007) / .005);
    double weight = 0;
    double radius = .35 * scale;
    for (size_t j = 0; j < weights.size(); j += 3)
    {
        weight += (weights[j] + slow * weights[j + 1] + shifted * weights[j + 2]) * kernel(residual / radius);
        radius *= 2;
    }
    return residual * std::max(0., weight);
}
/// Returns the median of the first used values in the buffer using nth_element and, for even counts,
/// averages with the max of the lower half.
template <class Buffer>
double sample_median(Buffer values, size_t used)
{
    const auto mid = values.begin() + used / 2;
    std::nth_element(values.begin(), mid, values.begin() + used);
    return used % 2 ? *mid : (*mid + *std::max_element(values.begin(), mid)) * .5;
}

// A counted pair contributes to the process estimate only. A process has one vote.
inline std::optional<double> process_change(const std::array<Order, 48>& orders,
                                            const std::array<Counts, 48>& counts, double scale,
                                            bool score = false)
{
    if (!std::isfinite(scale) || scale <= 0)
        return std::nullopt;
    std::array<double, 48 * 15> logs{}, means{};
    size_t used = 0;
    unsigned accepted = 0;
    for (size_t g = 0; g < counts.size(); ++g)
    {
        const auto& row = counts[g];
        const auto& order = orders[g];
        std::array<bool, 4> complete{};
        for (size_t q = 0; q < 4; ++q)
            // Accept a count only if it is finite and positive so the subsequent log ratio is defined.
            complete[q] = std::all_of(row.begin() + 4 * q, row.begin() + 4 * q + 4,
                                      [](double c) { return c > 0 && std::isfinite(c); });
        if (std::count(complete.begin(), complete.end(), true) < 3)
            continue;
        ++accepted;
        for (size_t i = 1; i < 16; ++i)
        {
            if (order[i] == order[i - 1] || !complete[i / 4] || !complete[(i - 1) / 4])
                continue;
            const double d = std::log(row[i] / row[i - 1]);
            if (!std::isfinite(d))
                return std::nullopt;
            if (score)
                means[used] = .5 * (std::log(row[i]) + std::log(row[i - 1]));
            logs[used++] = order[i] ? d : -d;
        }
    }
    if (accepted < 44 || !used)
        return std::nullopt;
    double center = sample_median(logs, used);
    for (int step = 0; step < 5; ++step)
    {
        double total = 0, weighted = 0;
        for (size_t k = 0; k < used; ++k)
        {
            const double normalized = (logs[k] - center) / scale;
            const double w = 1 / (1 + normalized * normalized);
            total += w;
            weighted += w * logs[k];
        }
        center = weighted / total;
    }
    if (score)
    {
        const double typical = sample_median(means, used);
        double delta = 0;
        for (size_t k = 0; k < used; ++k)
            delta += adjustment(logs[k] - center, means[k] - typical, scale);
        center += std::clamp(delta / used, -.25 * scale, .25 * scale);
    }
    const double result = 100 * std::expm1(center);
    if (!std::isfinite(result) || result <= -100)
        return std::nullopt;
    return result;
}
