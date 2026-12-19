find_package(GTest REQUIRED)
include(GoogleTest)

add_executable(cyclemeter_tests
    fork_test.cpp
    histogram_test.cpp
    measurement_test.cpp
    region_samples_test.cpp
    report_test.cpp
    sampling_test.cpp
    support.cpp
    threads_test.cpp)
target_link_libraries(cyclemeter_tests PRIVATE cyclemeter::cyclemeter GTest::gtest GTest::gtest_main)
# histogram_test.cpp and region_samples_test.cpp exercise internal classes directly.
target_include_directories(cyclemeter_tests PRIVATE ${PROJECT_SOURCE_DIR}/src)
cyclemeter_enable_warnings(cyclemeter_tests)
gtest_discover_tests(cyclemeter_tests)

# The events of a process are final after its first measurement, so another choice needs another binary.
add_executable(cyclemeter_custom_events_test custom_events_test.cpp support.cpp)
target_link_libraries(cyclemeter_custom_events_test PRIVATE cyclemeter::cyclemeter GTest::gtest GTest::gtest_main)
cyclemeter_enable_warnings(cyclemeter_custom_events_test)
gtest_discover_tests(cyclemeter_custom_events_test)

# The exact sample limit is fixed before the first measurement.
add_executable(cyclemeter_exact_samples_test exact_samples_test.cpp support.cpp)
target_link_libraries(cyclemeter_exact_samples_test PRIVATE cyclemeter::cyclemeter GTest::gtest GTest::gtest_main)
cyclemeter_enable_warnings(cyclemeter_exact_samples_test)
gtest_discover_tests(cyclemeter_exact_samples_test)

# Whether threads count the kernel is final after the first measurement, too.
add_executable(cyclemeter_kernel_mode_test kernel_mode_test.cpp support.cpp)
target_link_libraries(cyclemeter_kernel_mode_test PRIVATE cyclemeter::cyclemeter GTest::gtest GTest::gtest_main)
cyclemeter_enable_warnings(cyclemeter_kernel_mode_test)
gtest_discover_tests(cyclemeter_kernel_mode_test)

add_executable(cyclemeter_disabled_macros_test disabled_macros_test.cpp)
target_compile_definitions(cyclemeter_disabled_macros_test PRIVATE CYCLEMETER_DISABLED)
target_link_libraries(cyclemeter_disabled_macros_test PRIVATE cyclemeter::cyclemeter GTest::gtest GTest::gtest_main)
cyclemeter_enable_warnings(cyclemeter_disabled_macros_test)
gtest_discover_tests(cyclemeter_disabled_macros_test)

find_package(Python3 COMPONENTS Interpreter)
if(Python3_Interpreter_FOUND)
    add_test(NAME compare_reports
        COMMAND ${Python3_EXECUTABLE} ${CMAKE_CURRENT_SOURCE_DIR}/compare_reports_test.py)
endif()
