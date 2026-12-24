cmake_minimum_required(VERSION 3.16)
project(cyclemeter_parser_demo LANGUAGES CXX)

find_package(cyclemeter 0.1 CONFIG REQUIRED)

add_executable(parser_baseline parser.cpp)
add_executable(parser_candidate parser.cpp)
target_compile_definitions(parser_candidate PRIVATE PARSER_VALIDATE_DIGITS)

foreach(target IN ITEMS parser_baseline parser_candidate)
    target_link_libraries(${target} PRIVATE cyclemeter::cyclemeter)
    set_target_properties(${target} PROPERTIES
        RUNTIME_OUTPUT_DIRECTORY_RELEASE "${CMAKE_CURRENT_BINARY_DIR}")
endforeach()
