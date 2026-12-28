# Build standalone measurement drivers. Platform and dependency checks below limit the optional
# comparison targets.
add_executable(cyclemeter_instrument_benchmark instrument_benchmark.cpp)
target_link_libraries(cyclemeter_instrument_benchmark PRIVATE cyclemeter::cyclemeter)
# The benchmark also times the internal histogram on its own.
target_include_directories(cyclemeter_instrument_benchmark PRIVATE ${PROJECT_SOURCE_DIR}/src)
cyclemeter_enable_warnings(cyclemeter_instrument_benchmark)

add_executable(cyclemeter_accuracy accuracy.cpp)
target_link_libraries(cyclemeter_accuracy PRIVATE cyclemeter::cyclemeter)
cyclemeter_enable_warnings(cyclemeter_accuracy)
option(CYCLEMETER_BENCHMARK_LIKWID "Enable the LIKWID Marker API reference workload" OFF)
if(CYCLEMETER_BENCHMARK_LIKWID)
    find_path(LIKWID_INCLUDE_DIR likwid-marker.h)
    find_library(LIKWID_LIBRARY likwid)
    target_include_directories(cyclemeter_accuracy SYSTEM PRIVATE ${LIKWID_INCLUDE_DIR})
    target_link_libraries(cyclemeter_accuracy PRIVATE ${LIKWID_LIBRARY})
    target_compile_definitions(cyclemeter_accuracy PRIVATE LIKWID_PERFMON)
endif()

if(CYCLEMETER_BUILD_LLVM_PASS AND NOT CYCLEMETER_DISABLE)
    foreach(mode baseline manual compiler)
        add_executable(cyclemeter_compiler_${mode} compiler_instrumentation.cpp)
        # cyclemeter_enable_compiler_instrumentation links the runtime for the compiler variant.
        if(NOT mode STREQUAL "compiler")
            target_link_libraries(cyclemeter_compiler_${mode} PRIVATE cyclemeter::cyclemeter)
        endif()
        cyclemeter_enable_warnings(cyclemeter_compiler_${mode})
    endforeach()
    target_compile_definitions(cyclemeter_compiler_manual PRIVATE CYCLEMETER_BENCHMARK_MANUAL)
    target_compile_definitions(cyclemeter_compiler_compiler PRIVATE CYCLEMETER_BENCHMARK_COMPILER)
    cyclemeter_enable_compiler_instrumentation(cyclemeter_compiler_compiler)
endif()

add_executable(cyclemeter_sampling_overhead sampling_overhead.cpp)
target_link_libraries(cyclemeter_sampling_overhead PRIVATE cyclemeter::cyclemeter)
cyclemeter_enable_warnings(cyclemeter_sampling_overhead)

if(CMAKE_SYSTEM_NAME STREQUAL "Linux" AND CMAKE_SYSTEM_PROCESSOR MATCHES "^(x86_64|amd64|AMD64)$"
   AND NOT CYCLEMETER_FORCE_PORTABLE)
    add_executable(cyclemeter_rdpmc_overhead rdpmc_overhead.cpp)
    target_include_directories(cyclemeter_rdpmc_overhead PRIVATE ${PROJECT_SOURCE_DIR}/src)
    target_link_libraries(cyclemeter_rdpmc_overhead PRIVATE cyclemeter::cyclemeter)
    cyclemeter_enable_warnings(cyclemeter_rdpmc_overhead)
endif()
