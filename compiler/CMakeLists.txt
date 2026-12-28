enable_language(C)
find_package(LLVM REQUIRED CONFIG)
if(NOT CMAKE_CXX_COMPILER_ID STREQUAL "Clang"
   OR NOT CMAKE_CXX_COMPILER_VERSION VERSION_EQUAL LLVM_PACKAGE_VERSION
   OR LLVM_VERSION_MAJOR LESS 20 OR LLVM_VERSION_MAJOR GREATER 21
   OR NOT (CMAKE_SYSTEM_NAME STREQUAL "Linux" OR CMAKE_SYSTEM_NAME STREQUAL "Darwin")
   OR NOT TARGET LLVM)
    message(FATAL_ERROR "Cyclemeter compiler instrumentation needs matching Clang and shared LLVM 20 or 21 on Linux or macOS")
endif()

add_library(cyclemeter_llvm_pass MODULE instrumentation_pass.cpp)
target_compile_features(cyclemeter_llvm_pass PRIVATE cxx_std_17)
target_include_directories(cyclemeter_llvm_pass SYSTEM PRIVATE ${LLVM_INCLUDE_DIRS})
target_link_libraries(cyclemeter_llvm_pass PRIVATE LLVM)
cyclemeter_enable_warnings(cyclemeter_llvm_pass)
target_sources(cyclemeter PRIVATE ${PROJECT_SOURCE_DIR}/src/compiler_instrumentation.cpp)
target_compile_definitions(cyclemeter PRIVATE CYCLEMETER_BUILD_COMPILER_HOOKS)

# The empty forced-include file puts the pass build in the compiler's dependency file.
set(pass_stamp "${CMAKE_CURRENT_BINARY_DIR}/cyclemeter_pass_dependency.h")
add_custom_command(OUTPUT "${pass_stamp}"
    COMMAND ${CMAKE_COMMAND} -E touch "${pass_stamp}"
    DEPENDS cyclemeter_llvm_pass
    VERBATIM)
add_custom_target(cyclemeter_llvm_pass_dependency DEPENDS "${pass_stamp}")

# Public CMake helper that links the target to the Cyclemeter runtime and, unless disabled, loads
# the LLVM pass plugin and force-includes the dependency stamp so pass rebuilds trigger recompiles.
function(cyclemeter_enable_compiler_instrumentation target)
    target_link_libraries(${target} PRIVATE cyclemeter::cyclemeter)
    if(NOT CYCLEMETER_DISABLE)
        get_target_property(pass_dir cyclemeter_llvm_pass BINARY_DIR)
        add_dependencies(${target} cyclemeter_llvm_pass_dependency)
        target_compile_options(${target} PRIVATE
            "$<$<COMPILE_LANGUAGE:CXX>:-fpass-plugin=$<TARGET_FILE:cyclemeter_llvm_pass>>"
            "$<$<COMPILE_LANGUAGE:CXX>:SHELL:-include '${pass_dir}/cyclemeter_pass_dependency.h'>")
    endif()
endfunction()
