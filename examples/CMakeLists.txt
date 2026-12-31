# Link small consumers against the public target to demonstrate manual marking, custom events and
# optional compiler instrumentation.
add_executable(cyclemeter_basic_usage basic_usage.cpp)
target_link_libraries(cyclemeter_basic_usage PRIVATE cyclemeter::cyclemeter)
cyclemeter_enable_warnings(cyclemeter_basic_usage)

add_executable(cyclemeter_custom_events custom_events.cpp)
target_link_libraries(cyclemeter_custom_events PRIVATE cyclemeter::cyclemeter)
cyclemeter_enable_warnings(cyclemeter_custom_events)

if(CYCLEMETER_BUILD_LLVM_PASS AND NOT CYCLEMETER_DISABLE)
    add_executable(cyclemeter_compiler_example compiler_instrumentation.cpp)
    cyclemeter_enable_compiler_instrumentation(cyclemeter_compiler_example)
    cyclemeter_enable_warnings(cyclemeter_compiler_example)
endif()

add_executable(cyclemeter_sampling_pilot sampling_pilot.cpp)
target_link_libraries(cyclemeter_sampling_pilot PRIVATE cyclemeter::cyclemeter)
cyclemeter_enable_warnings(cyclemeter_sampling_pilot)
