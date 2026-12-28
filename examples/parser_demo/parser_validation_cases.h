#pragma once

#include <array>
#include <cstdint>
#include <optional>
#include <string_view>

namespace cyclemeter::parser_demo
{

/// Pair a record with its expected parse result so staged and single-pass builds can use the same
/// acceptance cases.
struct ParserValidationCase
{
    std::string_view record;
    std::optional<std::uint64_t> expected;
};

inline constexpr std::array parser_validation_cases{
    // Accepted: canonical Cyclemeter three-field unsigned decimal records.
    ParserValidationCase{"0,0,0", std::uint64_t{0}},
    ParserValidationCase{"1,2,3", std::uint64_t{6}},
    ParserValidationCase{"00,01,002", std::uint64_t{3}},
    ParserValidationCase{"0000000000,0,1", std::uint64_t{1}},
    ParserValidationCase{"4294967295,0,0", std::uint64_t{4294967295ULL}},
    ParserValidationCase{"4294967295,4294967295,4294967295", std::uint64_t{12884901885ULL}},
    ParserValidationCase{"1000000000,2000000000,3000000000", std::uint64_t{6000000000ULL}},

    // Rejected: whitespace must not be tolerated around fields.
    ParserValidationCase{" 1,2,3", std::nullopt},
    ParserValidationCase{"1,2,3 ", std::nullopt},
    ParserValidationCase{"1, 2,3", std::nullopt},
    ParserValidationCase{"1,2 ,3", std::nullopt},
    ParserValidationCase{"\t1,2,3", std::nullopt},

    // Rejected: signed values are not unsigned decimals.
    ParserValidationCase{"-1,2,3", std::nullopt},
    ParserValidationCase{"1,+2,3", std::nullopt},

    // Rejected: per-field uint32_t overflow.
    ParserValidationCase{"4294967296,0,0", std::nullopt},
    ParserValidationCase{"0,0,99999999999", std::nullopt},

    // Rejected: trailing letters / non-digit payload after a field.
    ParserValidationCase{"1a,2,3", std::nullopt},
    ParserValidationCase{"1,2,3x", std::nullopt},
    ParserValidationCase{"0x1,2,3", std::nullopt},

    // Reject U+FF11 FULLWIDTH DIGIT ONE. This parser accepts only ASCII decimal digits.
    ParserValidationCase{"\xEF\xBC\x91,2,3", std::nullopt},

    // Rejected: embedded NUL byte, parsed via explicit length.
    ParserValidationCase{std::string_view{"1,2,3\0", 6}, std::nullopt},
    ParserValidationCase{std::string_view{"1,2\0,3", 6}, std::nullopt},

    // Rejected: empty, missing, and extra fields.
    ParserValidationCase{"", std::nullopt},
    ParserValidationCase{"1,2", std::nullopt},
    ParserValidationCase{"1,,3", std::nullopt},
    ParserValidationCase{",2,3", std::nullopt},
    ParserValidationCase{"1,2,", std::nullopt},
    ParserValidationCase{"1,2,3,4", std::nullopt},
};

}  // namespace cyclemeter::parser_demo
