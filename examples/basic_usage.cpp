// Measures two blocks and prints the report. Pass --json for the machine-readable form.
#include <cyclemeter/cyclemeter.h>
#include <cyclemeter/report.h>

#include <cstdint>
#include <iostream>
#include <numeric>
#include <string_view>
#include <vector>

namespace
{
/// Widen before multiplying and accumulate a checksum to give the explicitly timed block a result the
/// example can check.
std::uint64_t sum_of_squares(const std::vector<std::uint32_t>& numbers)
{
    std::uint64_t sum = 0;
    for (const std::uint32_t number : numbers)
        sum += std::uint64_t{number} * number;
    return sum;
}
}  // namespace

/// Measure arithmetic with explicit boundaries and vector reversal with a scope guard, then render the same
/// snapshot as text or JSON.
int main(int argument_count, char** arguments)
{
    std::vector<std::uint32_t> numbers(4096);
    std::iota(numbers.begin(), numbers.end(), 1U);

    std::uint64_t checksum = 0;
    for (int repetition = 0; repetition < 10'000; ++repetition)
    {
        CYCLEMETER_BEGIN(sum_of_squares);
        checksum += sum_of_squares(numbers);
        CYCLEMETER_END(sum_of_squares);

        {
            CYCLEMETER_SCOPE(reverse_numbers);
            std::vector<std::uint32_t> reversed(numbers.rbegin(), numbers.rend());
            checksum += reversed.front();
        }
    }

    const bool as_json = argument_count > 1 && std::string_view(arguments[1]) == "--json";
    const cyclemeter::Report report = cyclemeter::collect_report();
    if (as_json)
        cyclemeter::write_json_report(std::cout, report);
    else
        cyclemeter::write_text_report(std::cout, report);

    return checksum == 0 ? 1 : 0;
}
