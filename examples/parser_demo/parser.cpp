#include <cyclemeter/cyclemeter.h>
#include <cyclemeter/report.h>

#include <algorithm>
#include <charconv>
#include <cstdint>
#include <iostream>
#include <optional>
#include <string>
#include <string_view>
#include <system_error>
#include <vector>

namespace
{
std::optional<std::uint64_t> parse_record(std::string_view record)
{
    std::uint64_t total = 0;
    for (int column = 0; column < 3; ++column)
    {
        const auto comma = record.find(',');
        if (record.empty() || (comma == std::string_view::npos) != (column == 2))
            return std::nullopt;
        const auto field = record.substr(0, comma);
        if (field.empty())
            return std::nullopt;

#ifdef PARSER_VALIDATE_DIGITS
        // The candidate repeats the digit check before the numeric conversion.
        if (!std::all_of(field.begin(), field.end(), [](char digit) { return digit >= '0' && digit <= '9'; }))
            return std::nullopt;
#endif

        std::uint32_t number = 0;
        const auto conversion = std::from_chars(field.begin(), field.end(), number);
        if (conversion.ec != std::errc{} || conversion.ptr != field.end())
            return std::nullopt;
        total += number;
        if (comma != std::string_view::npos)
            record.remove_prefix(comma + 1);
    }
    return total;
}
}  // namespace

int main()
{
    std::vector<std::string> records;
    std::uint64_t expected_total = 0;
    for (std::uint32_t index = 0; index < 256; ++index)
    {
        const auto second = 1'000U + index;
        const auto third = 10'000U + index;
        records.push_back(std::to_string(index) + ',' + std::to_string(second) + ',' + std::to_string(third));
        expected_total += index + second + third;
    }

    constexpr unsigned sample_count = 101;
    cyclemeter::Options options;
    options.exact_samples_per_region = sample_count;
    cyclemeter::configure(options);

    for (unsigned sample = 0; sample < sample_count; ++sample)
    {
        std::uint64_t total = 0;
        unsigned parsed = 0;
        CYCLEMETER_BEGIN(parse_records);
        for (const auto& record : records)
        {
            const auto value = parse_record(record);
            if (value)
            {
                total += *value;
                ++parsed;
            }
        }
        CYCLEMETER_END(parse_records);
        if (parsed != records.size() || total != expected_total)
        {
            std::cerr << "Parser did not produce the expected result\n";
            return 1;
        }
    }

    cyclemeter::write_json_report(std::cout, cyclemeter::collect_report());
}
