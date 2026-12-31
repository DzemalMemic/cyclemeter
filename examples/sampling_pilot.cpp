#include <cyclemeter/cyclemeter.h>
#include <cyclemeter/leaf.h>
#include <cyclemeter/report.h>

#include <algorithm>
#include <charconv>
#include <chrono>
#include <cstdlib>
#include <iostream>
#include <string_view>
#include <vector>

// Sample a deterministic computation. The outer timer includes instrumentation in both treatments.
namespace
{
volatile std::uint64_t value = 1;
void process()
{
    for (unsigned i = 0; i < 128; ++i)
        value = value * 1664525 + 1013904223;
}
}  // namespace

int main(int argc, char** argv)
{
    using Clock = std::chrono::steady_clock;
    const bool pilot = argc == 2 && std::string_view(argv[1]) == "--pilot";
    if (argc != 1 && !pilot)
        return 2;
    const char* env = std::getenv("CYCLEMETER_PILOT_ONE_IN");
    const std::string_view setting = env ? env : "1";
    std::uint32_t interval = 0;
    const auto parsed = std::from_chars(setting.data(), setting.data() + setting.size(), interval);
    if (parsed.ec != std::errc{} || parsed.ptr != setting.data() + setting.size() || (!interval && !pilot))
        return 2;
    auto options = cyclemeter::leaf_options(cyclemeter::LeafMode::full);
    options.measure_one_in = std::max(interval, 1U);
    cyclemeter::configure(options);
    auto& region = cyclemeter::region("update");
    cyclemeter::prepare_region(region);
    constexpr unsigned calls = 200000;
    std::vector<std::int64_t> latency(calls);
    const auto start = Clock::now();
    for (auto& duration : latency)
    {
        const auto before = Clock::now();
        if (interval)
        {
            cyclemeter::ScopedMeasurement measurement(region);
            process();
        }
        else
            process();
        duration = std::chrono::duration_cast<std::chrono::nanoseconds>(Clock::now() - before).count();
    }
    const auto elapsed = std::chrono::duration_cast<std::chrono::nanoseconds>(Clock::now() - start);
    auto report = cyclemeter::collect_report();
    if (!pilot)
    {
        cyclemeter::write_json_report(std::cout, report);
        return 0;
    }
    std::uint64_t selected = 0, valid = 0;
    for (const auto& item : report.regions)
        if (item.name == "update")
        {
            selected = item.counter_eligible_samples + item.discarded_samples;
            // The pilot budgets collection of valid latency samples, including on portable builds.
            valid = item.latency_ns.samples;
        }
    std::sort(latency.begin(), latency.end());
    std::cout << "{\"one_in\":" << interval << ",\"operations\":" << calls
              << ",\"elapsed_ns\":" << elapsed.count() << ",\"p999_ns\":" << latency[calls - calls / 1000 - 1]
              << ",\"selected\":" << selected << ",\"valid\":" << valid << "}\n";
}
