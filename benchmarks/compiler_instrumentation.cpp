#include <cyclemeter/compiler.h>
#include <cyclemeter/cyclemeter.h>
#include <cyclemeter/report.h>

#include <charconv>
#include <chrono>
#include <cstdint>
#include <iostream>
#include <string_view>

namespace
{
constexpr std::uint64_t seed = 0x123456789abcdef0ULL;

#if defined(CYCLEMETER_BENCHMARK_COMPILER)
CYCLEMETER_FUNCTION("compiler_benchmark")
#endif
/// Keep the arithmetic kernel out of line and select annotation or manual scope by build variant to compare
/// instrumentation around the same work.
[[gnu::noinline]] std::uint64_t run_block(std::uint64_t state)
{
#if defined(CYCLEMETER_BENCHMARK_MANUAL)
    CYCLEMETER_SCOPE(compiler_benchmark);
#endif
    // Keep the same arithmetic between the measured boundaries in every variant.
    asm volatile("" : "+r"(state) : : "memory");
    auto result = ((state << 7) ^ (state >> 9)) + 0x9e3779b97f4a7c15ULL;
    asm volatile("" : "+r"(result) : : "memory");
    return result;
}
}  // namespace

/// Parse the iteration count and optional --report flag, run the selected build's kernel and print a JSON
/// report or per-iteration wall time.
int main(int argc, char** argv)
{
    std::uint64_t iterations = 1'000'000;
    const bool report = argc == 3 && std::string_view(argv[2]) == "--report";
    if (argc == 2 || report)
    {
        const std::string_view count{argv[1]};
        const auto end = count.data() + count.size();
        const auto parsed = std::from_chars(count.data(), end, iterations);
        if (parsed.ec != std::errc{} || parsed.ptr != end || iterations == 0)
            return 2;
    }
    else if (argc != 1)
        return 2;

    cyclemeter::Options options;
    options.events = {cyclemeter::HardwareEvent::cycles, cyclemeter::HardwareEvent::instructions};
    if (report)
        options.exact_samples_per_region = 65536;
    cyclemeter::configure(options);
    auto result = seed;
    for (unsigned i = 0; i < 4096; ++i)
        result = run_block(result);
    if (report)
        cyclemeter::reset();
    const auto start = std::chrono::steady_clock::now();
    for (std::uint64_t i = 0; i < iterations; ++i)
        result = run_block(result);
    const auto elapsed = std::chrono::steady_clock::now() - start;
    if (report)
        cyclemeter::write_json_report(std::cout, cyclemeter::collect_report());
    else
        std::cout << std::chrono::duration<double, std::nano>(elapsed).count() /
                         static_cast<double>(iterations)
                  << ' ' << result << '\n';
}
