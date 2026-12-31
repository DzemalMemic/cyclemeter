cmake_minimum_required(VERSION 3.16)

project(cyclemeter
    VERSION 0.1.7
    DESCRIPTION "Measures the CPU cost of code blocks with hardware performance counters"
    LANGUAGES CXX)

include(GNUInstallDirs)

string(COMPARE EQUAL "${CMAKE_SOURCE_DIR}" "${PROJECT_SOURCE_DIR}" CYCLEMETER_IS_TOP_LEVEL)

option(CYCLEMETER_BUILD_TESTS "Build the unit tests (needs GoogleTest)" OFF)
option(CYCLEMETER_BUILD_BENCHMARKS "Build the benchmark of the instrument itself" ${CYCLEMETER_IS_TOP_LEVEL})
option(CYCLEMETER_BUILD_EXAMPLES "Build the usage example" ${CYCLEMETER_IS_TOP_LEVEL})
option(CYCLEMETER_INSTALL "Generate install rules" ${CYCLEMETER_IS_TOP_LEVEL})
option(CYCLEMETER_DISABLE "Compile the CYCLEMETER_* macros to nothing in every target that links the library" OFF)
option(CYCLEMETER_BUILD_LLVM_PASS "Build opt-in Clang function instrumentation" OFF)
option(CYCLEMETER_FORCE_PORTABLE "Use only std::chrono: no hardware counters, no TSC" OFF)

if(CYCLEMETER_IS_TOP_LEVEL AND NOT CMAKE_BUILD_TYPE AND NOT CMAKE_CONFIGURATION_TYPES)
    set(CMAKE_BUILD_TYPE Release CACHE STRING "Build type" FORCE)
endif()

# Apply private warnings only to top-level GNU or Clang builds so embedding projects keep their own
# warning policy.
function(cyclemeter_enable_warnings target)
    if(CYCLEMETER_IS_TOP_LEVEL AND CMAKE_CXX_COMPILER_ID MATCHES "GNU|Clang")
        target_compile_options(${target} PRIVATE -Wall -Wextra -Wpedantic -Wshadow -Wconversion)
    endif()
endfunction()

if(CMAKE_SYSTEM_NAME STREQUAL "Linux" AND NOT CYCLEMETER_FORCE_PORTABLE)
    set(CYCLEMETER_COUNTER_SOURCES src/perf_events/counter_group.cpp)
else()
    set(CYCLEMETER_COUNTER_SOURCES "")
endif()

add_library(cyclemeter
    src/async.cpp
    src/benchmark.cpp
    src/cyclemeter.cpp
    src/event_list.cpp
    src/event_name.cpp
    src/histogram.cpp
    src/json_report.cpp
    src/leaf.cpp
    src/region_samples.cpp
    src/registry.cpp
    src/report.cpp
    src/text_report.cpp
    src/thread_context.cpp
    src/timestamp_clock.cpp
    ${CYCLEMETER_COUNTER_SOURCES})
add_library(cyclemeter::cyclemeter ALIAS cyclemeter)

target_compile_features(cyclemeter PUBLIC cxx_std_17)
set_target_properties(cyclemeter PROPERTIES CXX_EXTENSIONS OFF POSITION_INDEPENDENT_CODE ON)
target_include_directories(cyclemeter
    PUBLIC
        $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
        $<INSTALL_INTERFACE:${CMAKE_INSTALL_INCLUDEDIR}>
    PRIVATE
        ${CMAKE_CURRENT_SOURCE_DIR}/src)

find_package(Threads REQUIRED)
target_link_libraries(cyclemeter PUBLIC Threads::Threads)

if(CYCLEMETER_DISABLE)
    target_compile_definitions(cyclemeter PUBLIC CYCLEMETER_DISABLED)
endif()
if(CYCLEMETER_FORCE_PORTABLE)
    target_compile_definitions(cyclemeter PRIVATE CYCLEMETER_FORCE_PORTABLE)
endif()
cyclemeter_enable_warnings(cyclemeter)

if(CYCLEMETER_BUILD_LLVM_PASS)
    add_subdirectory(compiler)
endif()

if(CYCLEMETER_BUILD_TESTS)
    enable_testing()
    add_subdirectory(tests)
endif()
if(CYCLEMETER_BUILD_BENCHMARKS)
    add_subdirectory(benchmarks)
endif()
if(CYCLEMETER_BUILD_EXAMPLES)
    add_subdirectory(examples)
endif()

if(CYCLEMETER_INSTALL)
    include(CMakePackageConfigHelpers)
    add_executable(cyclemeter-probe tools/counter_probe.cpp)
    target_link_libraries(cyclemeter-probe PRIVATE cyclemeter::cyclemeter)
    cyclemeter_enable_warnings(cyclemeter-probe)
    install(TARGETS cyclemeter-probe RUNTIME DESTINATION ${CMAKE_INSTALL_BINDIR})
    install(PROGRAMS tools/cyclemeter_cli.py DESTINATION ${CMAKE_INSTALL_BINDIR} RENAME cyclemeter)
    install(FILES tools/run_pairs.py tools/compare_reports.py tools/sampling_plan.py DESTINATION ${CMAKE_INSTALL_BINDIR}/cyclemeter_tools)

    install(TARGETS cyclemeter EXPORT cyclemeterTargets
        ARCHIVE DESTINATION ${CMAKE_INSTALL_LIBDIR}
        LIBRARY DESTINATION ${CMAKE_INSTALL_LIBDIR}
        RUNTIME DESTINATION ${CMAKE_INSTALL_BINDIR})
    install(DIRECTORY include/ DESTINATION ${CMAKE_INSTALL_INCLUDEDIR})
    install(FILES LICENSE DESTINATION ${CMAKE_INSTALL_DATADIR}/licenses/cyclemeter)
    install(PROGRAMS tools/compare_reports.py DESTINATION ${CMAKE_INSTALL_BINDIR} RENAME cyclemeter-compare)
    install(PROGRAMS tools/run_pairs.py DESTINATION ${CMAKE_INSTALL_BINDIR} RENAME cyclemeter-run)
    install(EXPORT cyclemeterTargets
        NAMESPACE cyclemeter::
        DESTINATION ${CMAKE_INSTALL_LIBDIR}/cmake/cyclemeter)

    configure_package_config_file(cmake/cyclemeterConfig.cmake.in
        ${CMAKE_CURRENT_BINARY_DIR}/cyclemeterConfig.cmake
        INSTALL_DESTINATION ${CMAKE_INSTALL_LIBDIR}/cmake/cyclemeter)
    write_basic_package_version_file(
        ${CMAKE_CURRENT_BINARY_DIR}/cyclemeterConfigVersion.cmake
        COMPATIBILITY SameMajorVersion)
    install(FILES
        ${CMAKE_CURRENT_BINARY_DIR}/cyclemeterConfig.cmake
        ${CMAKE_CURRENT_BINARY_DIR}/cyclemeterConfigVersion.cmake
        DESTINATION ${CMAKE_INSTALL_LIBDIR}/cmake/cyclemeter)
endif()
