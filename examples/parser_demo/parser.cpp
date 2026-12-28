#include "parser_validation_cases.h"

#include <cyclemeter/cyclemeter.h>
#include <cyclemeter/report.h>

#include <algorithm>
#include <array>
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
/// Reject empty fields. The optional digit scan lets the demo compare separate validation with relying on
/// conversion.
bool valid_field(std::string_view field)
{
    if (field.empty())
        return false;
#ifdef PARSER_LEGACY_DIGIT_SCAN
    // The baseline preserves the extra scan for the before-and-after comparison.
    // Accept only ASCII decimal digits in the legacy scan so its extra validation cost can be
    // isolated.
    return std::all_of(field.begin(), field.end(), [](char digit) { return digit >= '0' && digit <= '9'; });
#else
    return true;
#endif
}

/// Parse a base-ten unsigned integer without copying. Reject overflow or unconsumed characters so a numeric
/// prefix cannot pass as a complete field.
std::optional<std::uint32_t> convert_field(std::string_view field)
{
    std::uint32_t number = 0;
    const auto conversion = std::from_chars(field.begin(), field.end(), number, 10);
    if (conversion.ec != std::errc{} || conversion.ptr != field.end())
        return std::nullopt;
    return number;
}

#ifdef PARSER_PROFILE_STAGES
using RecordFields = std::array<std::string_view, 3>;

/// Time delimiter scanning separately. Store three views into each original record and reject any other
/// column count.
bool find_fields(const std::vector<std::string>& records, std::vector<RecordFields>& fields)
{
    CYCLEMETER_SCOPE(find_commas);
    for (std::size_t index = 0; index < records.size(); ++index)
    {
        std::string_view record = records[index];
        auto& columns = fields[index];
        for (std::size_t column = 0; column < columns.size(); ++column)
        {
            const bool last = column + 1 == columns.size();
            const auto comma = record.find(',');
            if ((comma == std::string_view::npos) != last)
                return false;
            columns[column] = record.substr(0, comma);
            if (!last)
                record.remove_prefix(comma + 1);
        }
    }
    return true;
}

/// Measure validation across the prepared views and stop at the first invalid field, isolating this stage
/// from conversion.
bool validate_fields(const std::vector<RecordFields>& fields)
{
    CYCLEMETER_SCOPE(validate_digits);
    for (const auto& record : fields)
        for (const auto field : record)
            if (!valid_field(field))
                return false;
    return true;
}

/// Time numeric conversion of the prepared fields and sum their values for the correctness check. Propagate
/// conversion failure as an empty optional.
std::optional<std::uint64_t> convert_fields(const std::vector<RecordFields>& fields)
{
    CYCLEMETER_SCOPE(convert_numbers);
    std::uint64_t total = 0;
    for (const auto& record : fields)
        for (const auto field : record)
        {
            const auto value = convert_field(field);
            if (!value)
                return std::nullopt;
            total += *value;
        }
    return total;
}
#else
/// Parse exactly three validated fields in one pass and return their sum so the single-stage benchmark has
/// a checkable result.
std::optional<std::uint64_t> parse_record(std::string_view record)
{
    std::uint64_t total = 0;
    for (int column = 0; column < 3; ++column)
    {
        const auto comma = record.find(',');
        if (record.empty() || (comma == std::string_view::npos) != (column == 2))
            return std::nullopt;
        const auto field = record.substr(0, comma);
        if (!valid_field(field))
            return std::nullopt;
        const auto value = convert_field(field);
        if (!value)
            return std::nullopt;
        total += *value;
        if (comma != std::string_view::npos)
            record.remove_prefix(comma + 1);
    }
    return total;
}
#endif
/// Run the selected parser against shared valid and invalid inputs so changes to the measured
/// implementation can be checked for equivalent results.
bool check_parser_inputs()
{
    using cyclemeter::parser_demo::parser_validation_cases;
    bool passed = true;
    for (std::size_t index = 0; index < parser_validation_cases.size(); ++index)
    {
        const auto& test = parser_validation_cases[index];
#ifdef PARSER_PROFILE_STAGES
        const std::vector<std::string> records{std::string(test.record)};
        std::vector<RecordFields> fields(records.size());
        const auto result =
            find_fields(records, fields) && validate_fields(fields) ? convert_fields(fields) : std::nullopt;
#else
        const auto result = parse_record(test.record);
#endif
        if (result != test.expected)
        {
            std::cerr << "Unexpected validation result in case " << index + 1 << '\n';
            passed = false;
        }
    }
    return passed;
}
}  // namespace

/// Prepare the sample records, run the selected measurement path and check the result so timing is tied to
/// a known workload.
int main(int argument_count, char** arguments)
{
    if (argument_count == 2 && std::string_view(arguments[1]) == "--check-inputs")
        return check_parser_inputs() ? 0 : 1;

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

#ifdef PARSER_PROFILE_STAGES
    // Allocate the intermediate views before any measured phase.
    std::vector<RecordFields> fields(records.size());
#endif
    for (unsigned sample = 0; sample < sample_count; ++sample)
    {
#ifdef PARSER_PROFILE_STAGES
        const auto total =
            find_fields(records, fields) && validate_fields(fields) ? convert_fields(fields) : std::nullopt;
        if (!total || *total != expected_total)
#else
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
#endif
        {
            std::cerr << "Parser did not produce the expected result\n";
            return 1;
        }
    }

    cyclemeter::write_json_report(std::cout, cyclemeter::collect_report());
}
