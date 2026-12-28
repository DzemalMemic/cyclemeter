cmake_minimum_required(VERSION 3.16)
project(cyclemeter_parser_demo LANGUAGES CXX)
# Build the parser variants against the installed package and register shared validation cases
# with CTest. The comparison script runs only the selected binaries and skips these checks.

find_package(cyclemeter 0.1 CONFIG REQUIRED)

add_executable(parser_baseline parser.cpp)
add_executable(parser_candidate parser.cpp)
target_compile_definitions(parser_baseline PRIVATE PARSER_LEGACY_DIGIT_SCAN)

add_executable(parser_stages_baseline parser.cpp)
add_executable(parser_stages_candidate parser.cpp)
target_compile_definitions(parser_stages_baseline PRIVATE PARSER_PROFILE_STAGES PARSER_LEGACY_DIGIT_SCAN)
target_compile_definitions(parser_stages_candidate PRIVATE PARSER_PROFILE_STAGES)

enable_testing()
foreach(target IN ITEMS parser_baseline parser_candidate parser_stages_baseline parser_stages_candidate)
    target_link_libraries(${target} PRIVATE cyclemeter::cyclemeter)
    add_test(NAME ${target}_validation COMMAND ${target} --check-inputs)
    set_target_properties(${target} PROPERTIES
        RUNTIME_OUTPUT_DIRECTORY_RELEASE "${CMAKE_CURRENT_BINARY_DIR}")
endforeach()
